"""Owned field report rows for the enclosing interception transaction."""
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.coalition import CoalitionResult
from app.combat.coalition_snapshot import (
    CoalitionSnapshot, replay, restore_result, restore_snapshot, result_adapter, snapshot_adapter, summary_result,
)
from app.combat.models import Battle, BattleRound
from app.combat.snapshot import fingerprint
from app.diplomacy.field_formations import report_id
from app.diplomacy.interception_battles import FieldEncounter, FieldPair, FieldParticipant, InterceptionBattle
from app.military.models import Army
from app.worlds.models import World


@dataclass(frozen=True)
class OwnedFieldReport:
    snapshot: CoalitionSnapshot
    result: CoalitionResult
    mission_id: UUID


def decoded(db: Session, battle: Battle) -> OwnedFieldReport:
    wid = battle.world_id
    binding = db.get(FieldParticipant, (wid, battle.id))
    if binding is None or binding.army_id != battle.army_id:
        raise RuntimeError('Missing field participant')
    mid = binding.mission_id
    encounter = db.get(FieldEncounter, (wid, mid))
    receipt = db.get(InterceptionBattle, (wid, mid))
    if encounter is None or receipt is None:
        raise RuntimeError('Missing field encounter')
    members = list(db.scalars(select(FieldParticipant).where(
        FieldParticipant.world_id == wid, FieldParticipant.mission_id == mid)))
    pairs = db.scalars(select(FieldPair).where(FieldPair.world_id == wid, FieldPair.mission_id == mid))
    if {(p.attacker_battle_id, p.defender_battle_id) for p in pairs} != {
            (receipt.attacker_battle_id, m.battle_id) for m in members if m.battle_id != receipt.attacker_battle_id}:
        raise RuntimeError('Incomplete opposing field reports')
    phases = list(db.scalars(select(BattleRound).where(BattleRound.world_id == wid,
        BattleRound.battle_id == receipt.defender_battle_id).order_by(BattleRound.sequence)))
    return restore_owned(battle, encounter, receipt, members, phases)


def restore_owned(battle: Battle, encounter: FieldEncounter, receipt: InterceptionBattle,
                  members: list[FieldParticipant], phases: list[BattleRound]) -> OwnedFieldReport:
    mid = encounter.mission_id
    wid = encounter.world_id
    snapshot = restore_snapshot(encounter.snapshot, encounter.snapshot_hash)
    if len(snapshot.attackers) != 1 or len(snapshot.defenders) < 2:
        raise RuntimeError('Invalid field formation count')
    attacker = snapshot.attackers[0].army_id
    carrier = snapshot.defenders[0].army_id
    forces = {f.army_id: f for f in (*snapshot.attackers, *snapshot.defenders)}
    source = forces.get(battle.army_id)
    if (source is None or (source.city_id, source.account_id) != (battle.city_id, battle.account_id)
            or battle.world_id != wid or battle.id != report_id(mid, battle.army_id)
            or (receipt.world_id, receipt.mission_id, receipt.catalog_id, receipt.settled_us)
            != (wid, mid, snapshot.catalog_id, battle.game_us)
            or receipt.attacker_battle_id != report_id(mid, attacker)
            or receipt.defender_battle_id != report_id(mid, carrier) or snapshot.source_army_id != carrier
            or battle.catalog_id != snapshot.catalog_id or battle.kind != 'pvp'
            or fingerprint(battle.snapshot) != battle.snapshot_hash
            or battle.snapshot.get('encounter_hash') != encounter.snapshot_hash
            or battle.snapshot.get('encounter_id') != str(mid)
            or battle.snapshot.get('source_side') != ('attacker' if battle.army_id == attacker else 'defender')):
        raise RuntimeError('Invalid field report binding')
    if (len(members) != len(forces) or {m.army_id for m in members} != set(forces)
            or any(m.world_id != wid or m.mission_id != mid or m.battle_id != report_id(mid, m.army_id)
                   or (m.escort_id is None) != (m.army_id in {attacker, carrier}) for m in members)):
        raise RuntimeError('Incomplete field participants')
    if (battle.snapshot.get('phase_count') != len(phases)
            or any((r.world_id, r.battle_id, r.sequence) != (wid, receipt.defender_battle_id, i)
                   for i, r in enumerate(phases))):
        raise RuntimeError('Incomplete field rounds')
    full = {**encounter.result, 'rounds': [r.payload for r in phases]}
    result = restore_result(full, {}, encounter.result_hash)
    if (battle.result != summary_result(full)
            or battle.result_hash != fingerprint({'result': full, 'effects': battle.effects})):
        raise RuntimeError('Invalid field result or effects')
    return OwnedFieldReport(snapshot, result, mid)


def write_reports(db: Session, world: World, interceptor_id: UUID, at: int,
                  snapshot: CoalitionSnapshot, result: CoalitionResult,
                  effects: dict[UUID, dict[str, Any]]) -> dict[UUID, Battle]:
    """Caller binds the native receipt and participant evidence before commit."""
    forces = (*snapshot.attackers, *snapshot.defenders)
    if (snapshot.catalog_id != world.catalog_id or len(snapshot.attackers) != 1
            or len(snapshot.defenders) < 2 or snapshot.source_army_id != snapshot.defenders[0].army_id
            or set(effects) != {f.army_id for f in forces} or not replay(snapshot, result)):
        raise RuntimeError('Invalid escorted field encounter')
    payload = snapshot_adapter.dump_python(snapshot, mode='json', exclude_none=True)
    full = result_adapter.dump_python(result, mode='json', exclude_none=True)
    # The primary reports must agree on every encounter fact under migration 0037.
    # Ownership lives on Battle, never in another owner's private effects.
    common = {'version': 2, 'encounter_id': str(interceptor_id), 'encounter_kind': 'field',
              'catalog_id': world.catalog_id, 'phase_count': len(result.rounds),
              'army_kind': 'field', 'encounter_hash': fingerprint(payload)}
    reports = {}
    for force in forces:
        army = db.get(Army, force.army_id)
        city = db.get(City, force.city_id)
        if (army is None or city is None or army.kind != 'field'
                or (army.world_id, army.city_id, army.account_id) != (world.id, force.city_id, force.account_id)
                or (city.world_id, city.account_id) != (world.id, force.account_id)):
            raise RuntimeError('Field report lost its formation owner')
        header = {**common, 'army_name': army.name, 'city_name': city.name,
                  'source_side': 'attacker' if force == snapshot.attackers[0] else 'defender'}
        own = effects[army.id]
        report = Battle(id=report_id(interceptor_id, army.id), world_id=world.id, army_id=army.id,
            city_id=city.id, account_id=city.account_id, catalog_id=world.catalog_id, kind='pvp', game_us=at,
            request_hash=fingerprint({'mission': str(interceptor_id), 'army': str(army.id),
                                      'snapshot': common['encounter_hash']}),
            snapshot=header, snapshot_hash=fingerprint(header), result=summary_result(full),
            result_hash=fingerprint({'result': full, 'effects': own}), effects=own)
        db.add(report)
        reports[army.id] = report
    db.flush()
    primary = reports[snapshot.source_army_id]
    for sequence, phase in enumerate(full['rounds']):
        db.add(BattleRound(world_id=world.id, battle_id=primary.id, sequence=sequence, payload=phase))
    db.flush()
    return reports


def bind_reports(db: Session, receipt: InterceptionBattle, snapshot: CoalitionSnapshot,
                 result: CoalitionResult, escort_ids: dict[UUID, UUID]) -> None:
    """Bind the primary receipt and every escort before any physical retreat."""
    mid = receipt.mission_id
    if (len(snapshot.attackers) != 1 or len(snapshot.defenders) < 2
            or receipt.attacker_battle_id != report_id(mid, snapshot.attackers[0].army_id)
            or receipt.defender_battle_id != report_id(mid, snapshot.defenders[0].army_id)
            or set(escort_ids) != {f.army_id for f in snapshot.defenders[1:]}
            or not replay(snapshot, result)):
        raise RuntimeError('Invalid escorted interception report set')
    payload = snapshot_adapter.dump_python(snapshot, mode='json', exclude_none=True)
    full = result_adapter.dump_python(result, mode='json', exclude_none=True)
    db.add(FieldEncounter(world_id=receipt.world_id, mission_id=mid, snapshot=payload,
        snapshot_hash=fingerprint(payload), result={k:v for k,v in full.items() if k != 'rounds'},
        result_hash=fingerprint({'result': full, 'effects': {}})))
    db.flush()
    for f in (*snapshot.attackers, *snapshot.defenders):
        db.add(FieldParticipant(world_id=receipt.world_id, battle_id=report_id(mid, f.army_id),
            mission_id=mid, army_id=f.army_id, escort_id=escort_ids.get(f.army_id)))
    db.flush()
    for defender in snapshot.defenders:
        db.add(FieldPair(world_id=receipt.world_id, mission_id=mid,
            attacker_battle_id=receipt.attacker_battle_id, defender_battle_id=report_id(mid, defender.army_id)))
    db.flush()
