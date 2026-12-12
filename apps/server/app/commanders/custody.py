"""Atomic actual city/field capture preparation and immutable owned evidence."""
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.engine import BattleResult
from app.combat.models import Battle
from app.combat.service import decoded
from app.combat.snapshot import Snapshot
from app.combat.coalition import CoalitionResult
from app.combat.coalition_snapshot import CoalitionSnapshot
from app.commanders import engine, persistence
from app.commanders.capture import CaptureEvidence, eligible, terms
from app.commanders.coalition_capture import CoalitionCapture, eligible as coalition_eligible
from app.commanders.custody_models import CommanderCapture
from app.commanders.models import Commander, CommanderReward
from app.content import Catalog, catalog_id
from app.diplomacy.attack_models import CityAttack
from app.diplomacy.interception_battles import FieldPair, InterceptionBattle
from app.diplomacy.coalition_city_models import CoalitionCityPair, CoalitionCityParticipant
from app.military.models import Army, UnitStack
from app.worlds.models import World, WorldClock


def prepare(db: Session, world: World, city: City, catalog: Catalog, battle_id: UUID,
            snapshot: Snapshot, result: BattleResult, game_us: int, effects: dict[str, Any],
            *, reward_source: str = 'pvp_city') -> None:
    """Finalize already awarded/wounded effects before immutable battle recording.

    Only real city/field resolvers call this; record() must succeed in that SAME
    transaction after both reports and the resolved encounter have been saved.
    """
    if catalog.commander_capture is None or 'commander' not in effects:
        return
    evidence = eligible(snapshot, result, kind='pvp')
    if evidence is None:
        return
    _prepare_commander(db, world, city, catalog, battle_id, snapshot.catalog_id, game_us, effects, reward_source)


def prepare_formation(db: Session, world: World, city: City, catalog: Catalog, battle_id: UUID,
                      snapshot: CoalitionSnapshot, result: CoalitionResult, army_id: UUID,
                      game_us: int, effects: dict[str, Any], *, reward_source: str = 'pvp_city') -> CoalitionCapture | None:
    """Prepare real owned v2 commander state before native PvP report recording.

    No synthetic v1 frame or receipt. The owning authorized native resolver MUST
    bind the losing/captor reports and custody evidence in the same transaction;
    this is not a public command and cannot replace that missing provenance.
    """
    if catalog.commander_capture is None or 'commander' not in effects:
        return None
    if catalog.reinforcement is None and not (reward_source == 'pvp_field' and catalog.escort is not None):
        raise ValueError('Coalition custody requires reinforcement rules')
    if (catalog.military is None or snapshot.military.units != catalog.military.units
            or snapshot.military.combat != catalog.military.combat):
        raise ValueError('Coalition custody changed frozen troop/combat definitions')
    candidate = coalition_eligible(snapshot, result, army_id, kind='pvp')
    if candidate is None:
        return None
    outcomes = {f.initial.army_id: f for f in (*result.attackers, *result.defenders)}
    own = outcomes[army_id]
    if (own.initial.city_id, own.initial.account_id) != (city.id, city.account_id):
        raise ValueError('Coalition custody requires the actual losing city')
    if effects['commander']['attack_permille'] != own.initial.side.commander_attack_permille:
        raise ValueError('Coalition custody changed the assigned commander factor')
    for identifier in (army_id, candidate.captor_army_id):
        formation = outcomes[identifier]
        army = db.get(Army, identifier)
        native_city = db.get(City, formation.initial.city_id)
        if (army is None or native_city is None or native_city.world_id != world.id
                or native_city.account_id != formation.initial.account_id
                or (army.world_id, army.city_id, army.account_id) != (
                    world.id, formation.initial.city_id, formation.initial.account_id)):
            raise ValueError('Coalition custody lost an actual native army owner')
        native = {s.unit: (s.count, s.wound_milli) for s in db.scalars(select(UnitStack).where(
            UnitStack.world_id == world.id, UnitStack.army_id == identifier, UnitStack.count > 0))}
        expected = {s.unit: (s.count, s.wound_milli) for s in formation.survivors
            if s.unit in snapshot.military.units and s.count > 0}
        if native != expected:
            raise ValueError('Coalition custody requires already applied native survivors')
    _prepare_commander(db, world, city, catalog, battle_id, snapshot.catalog_id, game_us, effects, reward_source)
    return candidate


def _prepare_commander(db: Session, world: World, city: City, catalog: Catalog, battle_id: UUID,
                      snapshot_catalog: str, game_us: int, effects: dict[str, Any], reward_source: str) -> None:
    if catalog_id(catalog) != world.catalog_id or snapshot_catalog != world.catalog_id or city.world_id != world.id:
        raise ValueError('Capture requires the actual immutable world catalog')
    assert catalog.commanders is not None and catalog.commander_capture is not None
    effect = effects['commander']
    row = persistence.own(db, world, city, UUID(effect['id']))
    reward = db.get(CommanderReward, (world.id, row.id, battle_id))
    if (reward_source not in {'pvp_city', 'pvp_field'} or reward is None or reward.source != reward_source or reward.game_us != game_us
            or reward.details.get('battle_effect') != effect or row.condition != 'wounded'
            or row.unavailable_until_us != effect['unavailable_until_us']):
        raise ValueError('Capture requires the actual losing commander battle effect')
    state = persistence.load(row, catalog.commanders)
    clock = db.get(WorldClock, world.id)
    assert clock is not None
    price = terms(catalog.commander_capture, captured_us=game_us,
        speed=clock.speed, level=engine.level(state, catalog.commanders),
        quantity_scale=catalog.quantity_scale)
    state.condition, state.unavailable_until_us = 'captured', price.release_due_us
    persistence.save(row, state, catalog.commanders)
    effect = {**effect, 'condition': 'captured', 'unavailable_until_us': price.release_due_us,
        'capture': {'release_due_us': price.release_due_us, 'ransom_quantity': price.ransom_quantity}}
    effects['commander'] = effect
    reward.details = {**reward.details, 'battle_effect': effect}
    db.flush()


def record(db: Session, world: World, catalog: Catalog, order: CityAttack | InterceptionBattle,
           battle: Battle, revision: int) -> CommanderCapture | None:
    if catalog.commander_capture is None:
        return None
    if (catalog_id(catalog) != world.catalog_id or order.world_id != world.id or order.catalog_id != world.catalog_id
            or order.outcome != 'battle' or battle.world_id != world.id or battle.catalog_id != world.catalog_id
            or battle.kind != 'pvp' or battle.game_us != order.settled_us):
        raise ValueError('Capture requires the actual owned PvP encounter')
    if battle.snapshot.get('version') == 2:
        if isinstance(order, InterceptionBattle):
            return _record_field(db, world, catalog, order, battle, revision)
        return _record_coalition(db, world, catalog, order, battle, revision)
    snapshot, result = decoded(db, battle)
    evidence = eligible(snapshot, result, kind=battle.kind)
    effect = battle.effects.get('commander')
    if evidence is None or effect is None:
        return None
    attacking = snapshot.source_side == 'attacker'
    loss_id, win_id = (order.attacker_battle_id, order.defender_battle_id) if attacking else (
        order.defender_battle_id, order.attacker_battle_id)
    owner = (order.city_id, order.account_id) if attacking else (order.target_city_id, order.target_account_id)
    captor = (order.target_city_id, order.target_account_id) if attacking else (order.city_id, order.account_id)
    winner = db.get(Battle, win_id)
    if battle.id != loss_id or (battle.city_id, battle.account_id) != owner or winner is None or (
            winner.world_id, winner.city_id, winner.account_id, winner.catalog_id, winner.kind, winner.game_us) != (
                world.id, *captor, world.catalog_id, 'pvp', battle.game_us):
        raise ValueError('Capture cannot cross battle ownership')
    winning_snapshot, winning_result = decoded(db, winner)
    if winning_snapshot.source_side != result.winner or winning_result != result:
        raise ValueError('Capture requires both reports from the same actual encounter')
    return _record_owned(db, world, catalog, order, battle, winner, effect, evidence, owner, captor, revision)


def _record_coalition(db: Session, world: World, catalog: Catalog, order: CityAttack,
                      battle: Battle, revision: int) -> CommanderCapture | None:
    from app.diplomacy.coalition_city_records import decoded as decoded_city
    owned = decoded_city(db, battle)
    if owned.encounter.mission_id != order.mission_id or owned.encounter.world_revision != revision:
        raise ValueError('Coalition capture lost its actual city event revision')
    candidate = coalition_eligible(owned.snapshot, owned.result, battle.army_id, kind=battle.kind)
    effect = battle.effects.get('commander')
    if candidate is None or effect is None:
        return None
    captor_binding = db.scalar(select(CoalitionCityParticipant).where(
        CoalitionCityParticipant.world_id == world.id, CoalitionCityParticipant.mission_id == order.mission_id,
        CoalitionCityParticipant.army_id == candidate.captor_army_id))
    if captor_binding is None:
        raise ValueError('Coalition capture lost its actual surviving custodian')
    winner = db.get(Battle, captor_binding.battle_id)
    assert winner is not None
    winning = decoded_city(db, winner)
    if (winning.result != owned.result or winning.snapshot != owned.snapshot
            or winner.snapshot['source_side'] != owned.result.winner):
        raise ValueError('Coalition capture requires actual opposing owner reports')
    attacking = owned.participant.role == 'attacker'
    abid, dbid = (battle.id, winner.id) if attacking else (winner.id, battle.id)
    pair = db.get(CoalitionCityPair, (world.id, order.mission_id, abid, dbid))
    if pair is None:
        raise ValueError('Coalition capture has no native opposing report pair')
    return _record_owned(db, world, catalog, pair, battle, winner, effect, candidate.evidence,
        (battle.city_id, battle.account_id), (winner.city_id, winner.account_id), revision)


def _record_field(db: Session, world: World, catalog: Catalog, order: InterceptionBattle,
                  battle: Battle, revision: int) -> CommanderCapture | None:
    from app.diplomacy.field_reports import decoded as decoded_field
    from app.diplomacy.field_formations import report_id
    owned = decoded_field(db, battle)
    if owned.mission_id != order.mission_id or order.world_revision != revision:
        raise ValueError('Field capture lost its interception revision')
    candidate = coalition_eligible(owned.snapshot, owned.result, battle.army_id, kind=battle.kind)
    effect = battle.effects.get('commander')
    if candidate is None or effect is None:
        return None
    winner = db.get(Battle, report_id(order.mission_id, candidate.captor_army_id))
    if winner is None or winner.world_id != world.id or winner.snapshot['source_side'] != owned.result.winner:
        raise ValueError('Field capture lost its surviving custodian')
    if decoded_field(db, winner) != owned:
        raise ValueError('Field capture crossed encounter histories')
    abid, dbid = (battle.id, winner.id) if battle.id == order.attacker_battle_id else (winner.id, battle.id)
    pair = db.get(FieldPair, (world.id, order.mission_id, abid, dbid))
    if pair is None:
        raise ValueError('Missing field capture pair')
    return _record_owned(db, world, catalog, pair, battle, winner, effect, candidate.evidence,
        (battle.city_id, battle.account_id), (winner.city_id, winner.account_id), revision)


def _record_owned(db: Session, world: World, catalog: Catalog, order: CityAttack | InterceptionBattle | CoalitionCityPair | FieldPair,
                  battle: Battle, winner: Battle, effect: dict[str, Any], evidence: CaptureEvidence,
                  owner: tuple[UUID, UUID], captor: tuple[UUID, UUID], revision: int) -> CommanderCapture:
    commander_id = UUID(effect['id'])
    identifier = uuid5(battle.id, str(commander_id))
    previous = db.get(CommanderCapture, (world.id, identifier))
    if previous is not None:
        return previous
    row = db.get(Commander, commander_id)
    reward = db.get(CommanderReward, (world.id, commander_id, battle.id))
    clock = db.get(WorldClock, world.id)
    if (row is None or (row.world_id, row.city_id, row.account_id, row.catalog_id) != (world.id, *owner, world.catalog_id)
            or clock is None or type(revision) is not int or clock.revision != revision
            or reward is None or reward.source != ('pvp_field' if isinstance(order, (InterceptionBattle, FieldPair)) else 'pvp_city')
            or reward.details.get('battle_effect') != effect
            or row.condition != 'captured' or effect['condition'] != 'captured'
            or row.role is not None or row.army_id is not None):
        raise ValueError('Capture lost its owned commander reward or world event')
    assert catalog.commanders is not None and catalog.commander_capture is not None
    captured_level = effect['level_after']
    if engine.level(persistence.load(row, catalog.commanders), catalog.commanders) != captured_level:
        raise ValueError('Capture level differs from the actual commander progression')
    price = terms(catalog.commander_capture, captured_us=battle.game_us, speed=clock.speed,
        level=captured_level, quantity_scale=catalog.quantity_scale)
    if (price.release_due_us != row.unavailable_until_us or effect.get('capture') != {
            'release_due_us': price.release_due_us, 'ransom_quantity': price.ransom_quantity}):
        raise ValueError('Capture terms changed after the battle')
    receipt = CommanderCapture(world_id=world.id, id=identifier, catalog_id=world.catalog_id,
        commander_id=commander_id, city_id=owner[0], account_id=owner[1], captor_city_id=captor[0],
        captor_account_id=captor[1], mission_id=order.mission_id if isinstance(order, CityAttack) else None,
        interception_mission_id=order.mission_id if isinstance(order, InterceptionBattle) else None, losing_battle_id=battle.id,
        coalition_mission_id=order.mission_id if isinstance(order, CoalitionCityPair) else None,
        field_mission_id=order.mission_id if isinstance(order, FieldPair) else None,
        winning_battle_id=winner.id, attacker_battle_id=order.attacker_battle_id,
        defender_battle_id=order.defender_battle_id, captured_us=battle.game_us,
        release_due_us=price.release_due_us, ransom_quantity=price.ransom_quantity, level=captured_level,
        initial_units=evidence.initial_units, initial_hp_milli=evidence.initial_hp_milli,
        lost_manpower=evidence.lost_manpower, world_revision=revision)
    db.add(receipt)
    db.flush()
    return receipt
