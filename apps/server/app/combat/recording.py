"""Shared immutable recording for development and real arrival battles."""
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.engine import BattleResult
from app.combat.models import Battle, BattleRound
from app.combat.snapshot import Snapshot, fingerprint, result_adapter, round_adapter, snapshot_adapter
from app.worlds.models import World


def record_battle(db: Session, world: World, city: City, army_id: UUID, battle_id: UUID, kind: str,
                  game_us: int, request_hash: str, snapshot: Snapshot, result: BattleResult, effects: dict[str,Any]) -> Battle:
    payload=snapshot_adapter.dump_python(snapshot,mode="json",exclude_none=True)
    full=result_adapter.dump_python(result,mode="json",exclude_none=True)
    record=Battle(id=battle_id,world_id=world.id,army_id=army_id,city_id=city.id,account_id=city.account_id,
        catalog_id=world.catalog_id,kind=kind,game_us=game_us,request_hash=request_hash,
        snapshot=payload,snapshot_hash=fingerprint(payload),result={k:v for k,v in full.items() if k!="rounds"},
        result_hash=fingerprint({"result":full,"effects":effects}),effects=effects)
    db.add(record)
    db.flush()
    for sequence,phase in enumerate(result.rounds):
        db.add(BattleRound(world_id=world.id,battle_id=battle_id,sequence=sequence,
            payload=round_adapter.dump_python(phase,mode="json",exclude_none=True)))
    return record
