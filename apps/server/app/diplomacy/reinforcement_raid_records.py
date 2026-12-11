"""One shared v2 resolution, real raid/station bindings and private own effects.

Internal event recording only. The caller must apply all effects and finalize
the native raid/mission/recovery/notifications in this same world transaction.
Version-aware HTTP presentation lives in combat.coalition_reports. Recording
does not enable the guarded raid callback or a selectable reinforcement source.
"""
import hashlib
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid5

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import world_clock
from app.combat.coalition import CoalitionResult
from app.combat.engine import Environment
from app.combat.coalition_snapshot import (
    CoalitionSnapshot, replay, restore_result, restore_snapshot, result_adapter, snapshot_adapter, validate_snapshot,
)
from app.combat.models import Battle
from app.combat.snapshot import fingerprint
from app.commanders.models import Commander, CommanderReward
from app.diplomacy.reinforcement_economy import occupants
from app.diplomacy.reinforcement_raid_models import ReinforcementRaidBattle, ReinforcementRaidParticipant, ReinforcementRaidRound
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.geography import tile
from app.military.models import Army, UnitStack
from app.npc.raids import Raid
from app.npc.raid_combat import decode_plan
from app.weather.engine import weather_at
from app.worlds.models import World
from app.worlds.service import visible_world, world_catalog


def battle_id(raid_id: UUID, army_id: UUID) -> UUID:
    return uuid5(raid_id, 'reinforcement-report:'+str(army_id))


def seed_for(world: World, raid: Raid) -> int:
    return int.from_bytes(hashlib.sha256(f'reinforcement-raid-1:{world.seed}:{raid.id}'.encode()).digest()[:8], 'big') % 2**63


def summary_result(result: dict[str, Any]) -> dict[str, Any]:
    return {key: result[key] for key in ('algorithm', 'military_content_hash', 'winner', 'reason')}


@dataclass(frozen=True)
class OwnedRaidReport:
    battle: Battle
    encounter: ReinforcementRaidBattle
    participant: ReinforcementRaidParticipant
    snapshot: CoalitionSnapshot
    result: CoalitionResult


def decoded(db: Session, battle: Battle) -> OwnedRaidReport:
    if fingerprint(battle.snapshot) != battle.snapshot_hash or battle.snapshot.get('version') != 2:
        raise RuntimeError('Reinforcement report header integrity failure')
    participant = db.get(ReinforcementRaidParticipant, (battle.world_id, battle.id))
    if participant is None or (participant.army_id, participant.city_id, participant.account_id) != (
            battle.army_id, battle.city_id, battle.account_id):
        raise RuntimeError('Reinforcement report lost owned participant binding')
    encounter = db.get(ReinforcementRaidBattle, (battle.world_id, participant.raid_id))
    if (encounter is None or battle.catalog_id != encounter.catalog_id or battle.game_us != encounter.settled_us
            or battle.kind != 'raid' or battle.snapshot.get('encounter_id') != str(encounter.raid_id)
            or battle.snapshot.get('source_army_id') != str(battle.army_id)):
        raise RuntimeError('Reinforcement report lost actual encounter binding')
    snapshot = restore_snapshot(encounter.snapshot, encounter.snapshot_hash)
    rounds = list(db.scalars(select(ReinforcementRaidRound).where(ReinforcementRaidRound.world_id == battle.world_id,
        ReinforcementRaidRound.raid_id == encounter.raid_id).order_by(ReinforcementRaidRound.sequence)))
    if [r.sequence for r in rounds] != list(range(encounter.phase_count)):
        raise RuntimeError('Reinforcement report lost complete shared rounds')
    full = {**encounter.result, 'rounds': [r.payload for r in rounds]}
    result = restore_result(full, {}, encounter.result_hash)
    if (battle.result != summary_result(encounter.result)
            or battle.result_hash != fingerprint({'result': full, 'effects': battle.effects})):
        raise RuntimeError('Reinforcement report result/effects integrity failure')
    bindings = list(db.scalars(select(ReinforcementRaidParticipant).where(
        ReinforcementRaidParticipant.world_id == battle.world_id, ReinforcementRaidParticipant.raid_id == encounter.raid_id)))
    if ({p.army_id for p in bindings} != {f.army_id for f in snapshot.defenders}
            or sum(p.role == 'garrison' for p in bindings) != 1):
        raise RuntimeError('Reinforcement report lost complete native participants')
    return OwnedRaidReport(battle, encounter, participant, snapshot, result)


def read_owned(db: Session, world: World, actor: UUID, report_id: UUID) -> OwnedRaidReport:
    visible_world(db, world.id, actor, lock=False)
    own = db.scalar(select(Battle).where(Battle.world_id == world.id, Battle.id == report_id, Battle.account_id == actor))
    if own is None:
        raise HTTPException(404, 'battle_not_found')
    return decoded(db, own)


def record(db: Session, world: World, raid: Raid, snapshot: CoalitionSnapshot, result: CoalitionResult,
           effects: dict[UUID, dict[str, Any]]) -> tuple[Battle, ...]:
    """Record calculated native-frame reports atomically; identical retry is read-only.

    The NPC event consumer finalizes real aftermath in the same transaction.
    Broader native/paid/PvP/physical-mode acceptance still gates source selection.
    """
    validate_snapshot(snapshot)
    catalog = world_catalog(db, world)
    if catalog.reinforcement is None or snapshot.catalog_id != world.catalog_id or raid.world_id != world.id:
        raise RuntimeError('Reinforcement raid recording requires its actual world policy')
    if snapshot.seed != seed_for(world, raid) or not replay(snapshot, result):
        raise RuntimeError('Reinforcement raid result is not its deterministic native calculation')
    armies = {f.army_id for f in snapshot.defenders}
    if len(armies) < 2 or set(effects) != armies:
        raise RuntimeError('Reinforcement raid requires all owned effects')
    payload = snapshot_adapter.dump_python(snapshot, mode='json', exclude_none=True)
    full = result_adapter.dump_python(result, mode='json', exclude_none=True)
    snapshot_hash, result_hash = fingerprint(payload), fingerprint({'result': full, 'effects': {}})
    previous = db.get(ReinforcementRaidBattle, (world.id, raid.id))
    if previous is not None:
        if (previous.snapshot_hash, previous.result_hash) != (snapshot_hash, result_hash):
            raise RuntimeError('Reinforcement raid receipt conflict')
        reports = []
        for army_id in sorted(armies, key=lambda a: a.int):
            prior = db.get(Battle, battle_id(raid.id, army_id))
            if prior is None or prior.effects != effects[army_id]:
                raise RuntimeError('Reinforcement raid owned receipt conflict')
            decoded(db, prior)
            reports.append(prior)
        return tuple(reports)
    host = db.get(City, raid.city_id)
    army = db.get(Army, snapshot.source_army_id)
    at = raid.due_us
    if (host is None or army is None or (army.world_id, army.city_id, army.account_id, army.kind) != (
            world.id, host.id, host.account_id, 'garrison') or raid.phase != 'outbound'
            or raid.changed_us != at or raid.battle_id is not None):
        raise RuntimeError('Reinforcement raid is not its owned actual arrival')
    position = db.get(CityPosition, (world.id, host.id))
    plan = decode_plan(raid)
    if (position is None or plan.points[plan.turn_index] != (position.x, position.y)
            or snapshot.environment != Environment(tile(world.seed, (position.x, position.y)).terrain,
                weather_at(world.seed, host.region, at).temperature)):
        raise RuntimeError('Reinforcement raid did not reach its actual target environment')
    missions = list(db.scalars(select(Mission).where(Mission.world_id == world.id,
        Mission.id.in_(occupants(world, host, at)))))
    by_army = {m.army_id: m for m in missions}
    if armies != {army.id, *by_army}:
        raise RuntimeError('Reinforcement raid snapshot omitted or invented physical defenders')
    assert catalog.military is not None
    if snapshot.military.units != catalog.military.units:
        raise RuntimeError('Reinforcement raid changed frozen troop definitions')
    owned: dict[UUID, tuple[Army, City]] = {}
    final_population: dict[UUID, int] = {}
    for outcome in result.defenders:
        initial = outcome.initial
        own_army, city = db.get(Army, initial.army_id), db.get(City, initial.city_id)
        if own_army is None or city is None or (own_army.world_id, own_army.city_id, own_army.account_id) != (
                world.id, initial.city_id, initial.account_id):
            raise RuntimeError('Reinforcement report requires actual owned army')
        owned[initial.army_id] = own_army, city
        remaining = {s.identifier: s for s in outcome.survivors}
        lost = {s.unit: s.count-remaining[s.identifier].count for s in initial.side.stacks
            if s.identifier == 'unit:'+s.unit and s.count != remaining[s.identifier].count}
        own = effects[initial.army_id]
        population = sum(count*catalog.military.units[unit].manpower for unit, count in lost.items())
        if (own.get('units_lost') != lost or own.get('population_lost') != population
                or own.get('damage_dealt_milli') != outcome.damage_dealt_milli
                or type(own.get('population_before')) is not int or type(own.get('population_after')) is not int
                or own['population_before']-own['population_after'] != population
                or (initial.army_id != army.id and own.get('buildings') != [])):
            raise RuntimeError('Reinforcement raid owned effects disagree with their formation')
        for survivor in outcome.survivors:
            if survivor.identifier == 'unit:'+survivor.unit:
                unit_row = db.get(UnitStack, (world.id, initial.army_id, survivor.unit))
                if unit_row is None or (unit_row.count, unit_row.wound_milli) != (survivor.count, survivor.wound_milli):
                    raise RuntimeError('Reinforcement raid unit effects have not been applied')
        final_population[initial.city_id] = min(final_population.get(initial.city_id, own['population_after']),
            own['population_after'])
        commander = own.get('commander')
        if initial.side.commander_attack_permille > 1000 and commander is None:
            raise RuntimeError('Reinforcement raid commander effect lacks owned reward evidence')
        if commander is not None:
            commander_id = UUID(commander['id'])
            commander_row = db.get(Commander, commander_id)
            receipt = db.get(CommanderReward, (world.id, commander_id, battle_id(raid.id, initial.army_id)))
            if (commander_row is None or (commander_row.city_id, commander_row.account_id) != (initial.city_id, initial.account_id)
                    or receipt is None or receipt.details.get('battle_effect') != commander):
                raise RuntimeError('Reinforcement raid commander effect lacks owned reward evidence')
    if any(city.population != final_population[city.id] for _, city in owned.values()):
        raise RuntimeError('Reinforcement raid population effects have not been applied')
    encounter = ReinforcementRaidBattle(world_id=world.id, raid_id=raid.id, catalog_id=world.catalog_id,
        army_id=army.id, city_id=host.id, account_id=host.account_id, settled_us=at,
        world_revision=world_clock(db, world).revision+1, phase_count=len(result.rounds),
        snapshot=payload, snapshot_hash=snapshot_hash, result={k: v for k, v in full.items() if k != 'rounds'}, result_hash=result_hash)
    db.add(encounter)
    db.flush()
    for sequence, round_payload in enumerate(full['rounds']):
        db.add(ReinforcementRaidRound(world_id=world.id, raid_id=raid.id, sequence=sequence, payload=round_payload))
    reports = []
    for source in sorted(snapshot.defenders, key=lambda f: f.army_id.int):
        own_army, city = owned[source.army_id]
        header = {'version': 2, 'encounter_id': str(raid.id), 'source_army_id': str(source.army_id),
            'catalog_id': world.catalog_id, 'source_side': 'defender', 'army_kind': own_army.kind,
            'army_name': own_army.name, 'city_name': city.name, 'phase_count': encounter.phase_count}
        bid = battle_id(raid.id, source.army_id)
        report = Battle(id=bid, world_id=world.id, army_id=source.army_id, city_id=source.city_id,
            account_id=source.account_id, catalog_id=world.catalog_id, kind='raid', game_us=at,
            request_hash=fingerprint({'raid': str(raid.id), 'army': str(source.army_id), 'snapshot': snapshot_hash}),
            snapshot=header, snapshot_hash=fingerprint(header), result=summary_result(encounter.result),
            result_hash=fingerprint({'result': full, 'effects': effects[source.army_id]}), effects=effects[source.army_id])
        db.add(report)
        db.flush()
        mission = by_army.get(source.army_id)
        db.add(ReinforcementRaidParticipant(world_id=world.id, battle_id=bid, raid_id=raid.id, army_id=source.army_id,
            city_id=source.city_id, account_id=source.account_id, mission_id=mission.id if mission else None,
            role='reinforcement' if mission else 'garrison'))
        db.flush()
        reports.append(report)
    return tuple(reports)
