"""One actual city-PvP coalition, single-copy rounds and private owner effects.

Called under the world event transaction after applied casualties/loot/capture
preparation, BEFORE closing held windows/resolving the accepted attack order.
"""
import hashlib
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import world_clock
from app.combat.coalition import CoalitionResult
from app.combat.coalition_snapshot import (
    CoalitionSnapshot, replay, restore_result, restore_snapshot, result_adapter, snapshot_adapter, summary_result, validate_snapshot,
)
from app.combat.engine import Environment
from app.combat.models import Battle
from app.combat.snapshot import fingerprint
from app.commanders.models import Commander, CommanderReward
from app.diplomacy.attack_models import CityAttack
from app.diplomacy.coalition_city_models import CoalitionCityBattle, CoalitionCityPair, CoalitionCityParticipant, CoalitionCityRound
from app.diplomacy.hostility import authorize
from app.diplomacy.protection import party
from app.diplomacy.reinforcement_economy import occupants
from app.diplomacy.reinforcements import owned as owned_support, valid as valid_support
from app.diplomacy.relations import latest, state as pair_state
from app.exploration.geography import tile
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.economy.models import EconomyCheckpoint
from app.military.models import Army, UnitStack
from app.weather.engine import weather_at
from app.worlds.models import World
from app.worlds.service import world_catalog


def battle_id(mission_id: UUID, army_id: UUID) -> UUID:
    return uuid5(mission_id, 'coalition-city-report:'+str(army_id))


def seed_for(world: World, mission: Mission) -> int:
    return int.from_bytes(hashlib.sha256(f'coalition-city-1:{world.seed}:{mission.id}'.encode()).digest()[:8], 'big') % 2**63


@dataclass(frozen=True)
class OwnedCityReport:
    battle: Battle
    encounter: CoalitionCityBattle
    participant: CoalitionCityParticipant
    snapshot: CoalitionSnapshot
    result: CoalitionResult


def decoded(db: Session, battle: Battle) -> OwnedCityReport:
    if fingerprint(battle.snapshot) != battle.snapshot_hash or battle.snapshot.get('version') != 2:
        raise RuntimeError('Coalition city report header integrity failure')
    binding = db.get(CoalitionCityParticipant, (battle.world_id, battle.id))
    if binding is None or (binding.army_id, binding.city_id, binding.account_id) != (
            battle.army_id, battle.city_id, battle.account_id):
        raise RuntimeError('Coalition city report lost owned participant binding')
    encounter = db.get(CoalitionCityBattle, (battle.world_id, binding.mission_id))
    if (encounter is None or battle.kind != 'pvp' or battle.catalog_id != encounter.catalog_id
            or battle.game_us != encounter.settled_us or battle.snapshot.get('encounter_id') != str(binding.mission_id)
            or battle.snapshot.get('source_army_id') != str(battle.army_id)
            or battle.snapshot.get('phase_count') != encounter.phase_count
            or battle.snapshot.get('source_side') != ('attacker' if binding.role == 'attacker' else 'defender')):
        raise RuntimeError('Coalition city report lost actual encounter binding')
    snapshot = restore_snapshot(encounter.snapshot, encounter.snapshot_hash)
    rounds = list(db.scalars(select(CoalitionCityRound).where(CoalitionCityRound.world_id == battle.world_id,
        CoalitionCityRound.mission_id == encounter.mission_id).order_by(CoalitionCityRound.sequence)))
    if [r.sequence for r in rounds] != list(range(encounter.phase_count)):
        raise RuntimeError('Coalition city report lost complete shared rounds')
    full = {**encounter.result, 'rounds': [r.payload for r in rounds]}
    result = restore_result(full, {}, encounter.result_hash)
    if battle.result != summary_result(encounter.result) or battle.result_hash != fingerprint({'result': full, 'effects': battle.effects}):
        raise RuntimeError('Coalition city report result/effects integrity failure')
    bindings = list(db.scalars(select(CoalitionCityParticipant).where(
        CoalitionCityParticipant.world_id == battle.world_id, CoalitionCityParticipant.mission_id == encounter.mission_id)))
    if ({p.army_id for p in bindings} != {f.army_id for f in (*snapshot.attackers, *snapshot.defenders)}
            or sum(p.role == 'attacker' for p in bindings) != 1 or sum(p.role == 'garrison' for p in bindings) != 1
            or {p.army_id for p in bindings if p.role == 'attacker'} != {f.army_id for f in snapshot.attackers}
            or {p.army_id for p in bindings if p.role == 'garrison'} != {snapshot.source_army_id}):
        raise RuntimeError('Coalition city report lost complete native participants')
    pairs = list(db.scalars(select(CoalitionCityPair).where(CoalitionCityPair.world_id == battle.world_id,
        CoalitionCityPair.mission_id == encounter.mission_id)))
    attacker = next(p.battle_id for p in bindings if p.role == 'attacker')
    if {(p.attacker_battle_id, p.defender_battle_id) for p in pairs} != {
            (attacker, p.battle_id) for p in bindings if p.role != 'attacker'}:
        raise RuntimeError('Coalition city report lost actual opposing pairs')
    return OwnedCityReport(battle, encounter, binding, snapshot, result)


def record(db: Session, world: World, mission: Mission, snapshot: CoalitionSnapshot, result: CoalitionResult,
           effects: dict[UUID, dict[str, Any]]) -> tuple[Battle, ...]:
    validate_snapshot(snapshot)
    catalog = world_catalog(db, world)
    if (catalog.reinforcement is None or catalog.city_combat is None or snapshot.catalog_id != world.catalog_id
            or mission.world_id != world.id or snapshot.seed != seed_for(world, mission) or not replay(snapshot, result)):
        raise RuntimeError('Coalition city requires its deterministic actual world calculation')
    forces = (*snapshot.attackers, *snapshot.defenders)
    if len(snapshot.attackers) != 1 or len(snapshot.defenders) < 2 or set(effects) != {f.army_id for f in forces}:
        raise RuntimeError('Coalition city requires all actual owner effects')
    payload = snapshot_adapter.dump_python(snapshot, mode='json', exclude_none=True)
    full = result_adapter.dump_python(result, mode='json', exclude_none=True)
    sh, rh = fingerprint(payload), fingerprint({'result': full, 'effects': {}})
    previous = db.get(CoalitionCityBattle, (world.id, mission.id))
    if previous is not None:
        if (previous.snapshot_hash, previous.result_hash) != (sh, rh):
            raise RuntimeError('Coalition city receipt conflict')
        prior = []
        for force in sorted(forces, key=lambda f: f.army_id.int):
            report = db.get(Battle, battle_id(mission.id, force.army_id))
            if report is None or report.effects != effects[force.army_id]:
                raise RuntimeError('Coalition city owned receipt conflict')
            decoded(db, report)
            prior.append(report)
        return tuple(prior)
    order = db.get(CityAttack, (world.id, mission.id))
    host_army = db.get(Army, snapshot.source_army_id)
    if order is None or host_army is None or order.settled_us is not None:
        raise RuntimeError('Coalition city requires its unresolved accepted order')
    host = db.get(City, order.target_city_id)
    attacker_city = db.get(City, mission.city_id)
    at = mission.settled_us
    if host is None or attacker_city is None:
        raise RuntimeError('Coalition city lost its native owners')
    plan = decode(mission)
    position = db.get(CityPosition, (world.id, host.id))
    if (mission.kind != 'city_attack' or mission.status != 'outbound' or mission.return_plan or mission.battle_id is not None
            or mission.recall_requested_us is not None or mission.step != plan.turn_index or position is None
            or plan.points[mission.step] != (position.x, position.y)
            or (host_army.world_id, host_army.city_id, host_army.account_id, host_army.kind) != (
                world.id, host.id, host.account_id, 'garrison')
            or (snapshot.attackers[0].army_id, snapshot.attackers[0].city_id, snapshot.attackers[0].account_id) != (
                mission.army_id, mission.city_id, mission.account_id)
            or snapshot.environment != Environment(tile(world.seed, (position.x, position.y)).terrain,
                weather_at(world.seed, host.region, at).temperature)):
        raise RuntimeError('Coalition city skipped its actual physical arrival')
    support = list(db.scalars(select(Mission).where(Mission.world_id == world.id,
        Mission.id.in_(occupants(world, host, at)))))
    by_army = {m.army_id: m for m in support}
    for member in support:
        accepted, _ = owned_support(db, world, catalog, member)
        provider = db.get(City, member.city_id)
        if (provider is None or member.settled_us != at or member.due_us <= at
                or not valid_support(db, world, provider, accepted)):
            raise RuntimeError('Coalition city support lost current consent or physical checkpoint')
    if {f.army_id for f in snapshot.defenders} != {host_army.id, *by_army}:
        raise RuntimeError('Coalition city omitted or invented physical defenders')
    assert catalog.military is not None
    if snapshot.military.units != catalog.military.units or snapshot.military.combat != catalog.military.combat:
        raise RuntimeError('Coalition city changed frozen troop/combat definitions')
    owners: dict[UUID, tuple[Army, City]] = {}
    population: dict[UUID, int] = {}
    for outcome in (*result.attackers, *result.defenders):
        source = outcome.initial
        army, city = db.get(Army, source.army_id), db.get(City, source.city_id)
        if army is None or city is None or (army.world_id, army.city_id, army.account_id) != (world.id, source.city_id, source.account_id):
            raise RuntimeError('Coalition city requires actual owned armies')
        owners[source.army_id] = army, city
        checkpoint = db.get(EconomyCheckpoint, (world.id, city.id))
        if checkpoint is None or checkpoint.catalog_id != world.catalog_id or checkpoint.settled_us != at:
            raise RuntimeError('Coalition city skipped an actual owner economy checkpoint')
        if source.army_id != mission.army_id:
            pair = pair_state(attacker_city.id, city.id, latest(db, world, attacker_city.id, city.id))
            if not authorize(party(db, world, attacker_city, catalog), party(db, world, city, catalog),
                    pair.relation, at, phase='arrival', visible=True).allowed:
                raise RuntimeError('Coalition city contains a protected or treaty-exempt defender')
        remaining = {s.identifier: s for s in outcome.survivors}
        lost = {s.unit: s.count-remaining[s.identifier].count for s in source.side.stacks
            if s.unit in snapshot.military.units and s.count != remaining[s.identifier].count}
        own = effects[source.army_id]
        manpower = sum(count*catalog.military.units[unit].manpower for unit, count in lost.items())
        if (own.get('units_lost') != lost or own.get('population_lost') != manpower
                or own.get('damage_dealt_milli') != outcome.damage_dealt_milli
                or type(own.get('population_before')) is not int or type(own.get('population_after')) is not int
                or own['population_before']-own['population_after'] != manpower
                or source.army_id != host_army.id and own.get('buildings') != []):
            raise RuntimeError('Coalition city owned effects disagree with their formation')
        for survivor in outcome.survivors:
            if survivor.unit in snapshot.military.units:
                row = db.get(UnitStack, (world.id, source.army_id, survivor.unit))
                if row is None or (row.count, row.wound_milli) != (survivor.count, survivor.wound_milli):
                    raise RuntimeError('Coalition city unit effects have not been applied')
        population[city.id] = min(population.get(city.id, own['population_after']), own['population_after'])
        reward = db.scalar(select(CommanderReward).where(CommanderReward.world_id == world.id,
            CommanderReward.event_id == battle_id(mission.id, army.id)))
        effect = own.get('commander')
        if (reward is None) != (effect is None) or source.side.commander_attack_permille > 1000 and effect is None:
            raise RuntimeError('Coalition city lost its actual commander reward')
        if effect is not None:
            commander = db.get(Commander, UUID(effect['id']))
            if (reward is None or commander is None or reward.commander_id != commander.id
                    or (commander.world_id, commander.city_id, commander.account_id) != (world.id, city.id, city.account_id)
                    or reward.source != 'pvp_city' or reward.game_us != at or reward.details.get('battle_effect') != effect):
                raise RuntimeError('Coalition city commander effect lacks owned reward evidence')
    if any(city.population != population[city.id] for _, city in owners.values()):
        raise RuntimeError('Coalition city population effects have not been applied')
    encounter = CoalitionCityBattle(world_id=world.id, mission_id=mission.id, catalog_id=world.catalog_id,
        army_id=host_army.id, city_id=host.id, account_id=host.account_id, settled_us=at,
        world_revision=world_clock(db, world).revision+1, phase_count=len(result.rounds),
        snapshot=payload, snapshot_hash=sh, result={k:v for k,v in full.items() if k != 'rounds'}, result_hash=rh)
    db.add(encounter)
    db.flush()
    for sequence, round_payload in enumerate(full['rounds']):
        db.add(CoalitionCityRound(world_id=world.id, mission_id=mission.id, sequence=sequence, payload=round_payload))
    reports = []
    for force in sorted(forces, key=lambda f: f.army_id.int):
        army, city = owners[force.army_id]
        role = 'attacker' if army.id == mission.army_id else 'garrison' if army.id == host_army.id else 'reinforcement'
        header = {'version':2, 'encounter_id':str(mission.id), 'source_army_id':str(army.id),
            'catalog_id':world.catalog_id, 'source_side':'attacker' if role == 'attacker' else 'defender',
            'army_kind':army.kind, 'army_name':army.name, 'city_name':city.name, 'phase_count':encounter.phase_count}
        bid = battle_id(mission.id, army.id)
        report = Battle(id=bid, world_id=world.id, army_id=army.id, city_id=city.id, account_id=city.account_id,
            catalog_id=world.catalog_id, kind='pvp', game_us=at,
            request_hash=fingerprint({'mission':str(mission.id), 'army':str(army.id), 'snapshot':sh}),
            snapshot=header, snapshot_hash=fingerprint(header), result=summary_result(encounter.result),
            result_hash=fingerprint({'result':full, 'effects':effects[army.id]}), effects=effects[army.id])
        db.add(report)
        db.flush()
        db.add(CoalitionCityParticipant(world_id=world.id, battle_id=bid, mission_id=mission.id,
            army_id=army.id, city_id=city.id, account_id=city.account_id, role=role,
            support_mission_id=by_army[army.id].id if role == 'reinforcement' else None))
        db.flush()
        reports.append(report)
    for force in snapshot.defenders:
        db.add(CoalitionCityPair(world_id=world.id, mission_id=mission.id,
            attacker_battle_id=battle_id(mission.id, mission.army_id), defender_battle_id=battle_id(mission.id, force.army_id)))
    db.flush()
    return tuple(reports)
