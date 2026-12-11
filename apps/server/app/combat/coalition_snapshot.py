"""Independent v2 coalition codec; legacy v1 payloads/hashes stay untouched."""
import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter

from app.combat.coalition import (
    ALGORITHM, CoalitionResult, Formation, prepare_coalition, simulate, validate_environment, validate_parties,
)
from app.combat.engine import Environment
from app.combat.rules import MilitaryCatalog
from app.combat.snapshot import fingerprint


@dataclass(frozen=True)
class CoalitionSnapshot:
    version: int
    algorithm: str
    catalog_id: str
    military: MilitaryCatalog
    seed: int
    environment: Environment
    attackers: tuple[Formation, ...]
    defenders: tuple[Formation, ...]
    source_army_id: UUID


snapshot_adapter: TypeAdapter[CoalitionSnapshot] = TypeAdapter(CoalitionSnapshot)
result_adapter: TypeAdapter[CoalitionResult] = TypeAdapter(CoalitionResult)


def summary_result(result: dict[str, Any]) -> dict[str, Any]:
    return {key: result[key] for key in ('algorithm', 'military_content_hash', 'winner', 'reason')}


def validate_snapshot(value: CoalitionSnapshot) -> None:
    if value.version != 2 or value.algorithm != ALGORITHM:
        raise RuntimeError('Unsupported coalition snapshot')
    validate_environment(value.military, value.environment, value.seed)
    profiles = {**value.military.units, **value.military.defenses}
    a, d = prepare_coalition(value.attackers, profiles), prepare_coalition(value.defenders, profiles)
    validate_parties(a, d)
    if value.source_army_id not in {p.formation.army_id for p in a+d}:
        raise RuntimeError('Coalition report source is not a participant')


def restore_snapshot(payload: dict[str, Any], expected_hash: str) -> CoalitionSnapshot:
    if fingerprint(payload) != expected_hash:
        raise RuntimeError('Coalition snapshot integrity failure')
    value = snapshot_adapter.validate_json(json.dumps(payload), strict=True)
    validate_snapshot(value)
    return value


def restore_result(payload: dict[str, Any], effects: dict[str, Any], expected_hash: str) -> CoalitionResult:
    if fingerprint({'result': payload, 'effects': effects}) != expected_hash:
        raise RuntimeError('Coalition result integrity failure')
    value = result_adapter.validate_json(json.dumps(payload), strict=True)
    if value.algorithm != ALGORITHM:
        raise RuntimeError('Unsupported coalition result')
    return value


def replay(snapshot: CoalitionSnapshot, stored: CoalitionResult) -> bool:
    validate_snapshot(snapshot)
    return simulate(snapshot.military, snapshot.attackers, snapshot.defenders,
        snapshot.environment, snapshot.seed) == stored
