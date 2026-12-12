"""Owned field report rows for the enclosing interception transaction."""
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.coalition import CoalitionResult
from app.combat.coalition_snapshot import (
    CoalitionSnapshot, replay, result_adapter, snapshot_adapter, summary_result,
)
from app.combat.models import Battle, BattleRound
from app.combat.snapshot import fingerprint
from app.diplomacy.field_formations import report_id
from app.diplomacy.interception_battles import FieldEncounter, FieldParticipant, InterceptionBattle
from app.military.models import Army
from app.worlds.models import World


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
