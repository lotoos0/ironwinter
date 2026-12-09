"""Atomic actual city/field capture preparation and immutable owned evidence."""
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.engine import BattleResult
from app.combat.models import Battle
from app.combat.service import decoded
from app.combat.snapshot import Snapshot
from app.commanders import engine, persistence
from app.commanders.capture import eligible, terms
from app.commanders.custody_models import CommanderCapture
from app.commanders.models import Commander, CommanderReward
from app.content import Catalog, catalog_id
from app.diplomacy.attack_models import CityAttack
from app.diplomacy.interception_battles import InterceptionBattle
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
    if catalog_id(catalog) != world.catalog_id or snapshot.catalog_id != world.catalog_id or city.world_id != world.id:
        raise ValueError('Capture requires the actual immutable world catalog')
    assert catalog.commanders is not None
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
            or reward is None or reward.source != ('pvp_field' if isinstance(order, InterceptionBattle) else 'pvp_city')
            or reward.details.get('battle_effect') != effect
            or row.condition != 'captured' or effect['condition'] != 'captured'
            or row.role is not None or row.army_id is not None):
        raise ValueError('Capture lost its owned commander reward or world event')
    assert catalog.commanders is not None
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
        captor_account_id=captor[1], mission_id=None if isinstance(order, InterceptionBattle) else order.mission_id,
        interception_mission_id=order.mission_id if isinstance(order, InterceptionBattle) else None, losing_battle_id=battle.id,
        winning_battle_id=winner.id, attacker_battle_id=order.attacker_battle_id,
        defender_battle_id=order.defender_battle_id, captured_us=battle.game_us,
        release_due_us=price.release_due_us, ransom_quantity=price.ransom_quantity, level=captured_level,
        initial_units=evidence.initial_units, initial_hp_milli=evidence.initial_hp_milli,
        lost_manpower=evidence.lost_manpower, world_revision=revision)
    db.add(receipt)
    db.flush()
    return receipt
