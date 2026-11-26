"""Strict battle snapshot/result codec with reproducible integrity hashes."""
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from pydantic import TypeAdapter

from app.combat.engine import BattleResult, Environment, Round, Side
from app.combat.rules import MilitaryCatalog
from app.content import canonical


@dataclass(frozen=True)
class Snapshot:
    version: int
    catalog_id: str
    military: MilitaryCatalog
    seed: int
    environment: Environment
    attacker: Side
    defender: Side
    source_side: str
    army_name: str
    city_name: str
    army_kind: str = "garrison"


snapshot_adapter: TypeAdapter[Snapshot] = TypeAdapter(Snapshot)
result_adapter: TypeAdapter[BattleResult] = TypeAdapter(BattleResult)
round_adapter: TypeAdapter[Round] = TypeAdapter(Round)


def fingerprint(value: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def restore_snapshot(payload: dict[str, Any], expected_hash: str) -> Snapshot:
    if fingerprint(payload) != expected_hash:
        raise RuntimeError("Battle snapshot integrity failure")
    result = snapshot_adapter.validate_json(json.dumps(payload), strict=True)
    if result.version != 1 or result.source_side not in {"attacker", "defender"}:
        raise RuntimeError("Unsupported battle snapshot")
    return result


def restore_result(payload: dict[str, Any], rounds: list[dict[str, Any]], effects: dict[str, Any], expected_hash: str) -> BattleResult:
    complete = {**payload, "rounds": rounds}
    if fingerprint({"result": complete, "effects": effects}) != expected_hash:
        raise RuntimeError("Battle result integrity failure")
    return result_adapter.validate_json(json.dumps(complete), strict=True)
