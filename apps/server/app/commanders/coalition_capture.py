"""Owned v2 capture qualification; native PvP provenance/custody stays outside.

No v1 battle projection. This policy neither authorizes a fight nor grants
custody: the application must bind both actual owners/reports in its transaction.
"""
import hashlib
import json
from dataclasses import dataclass
from uuid import UUID

from app.combat.coalition import ALGORITHM, CoalitionResult, prepare_coalition
from app.combat.coalition_snapshot import CoalitionSnapshot, validate_snapshot
from app.combat.engine import HP_SCALE
from app.commanders.capture import CaptureEvidence


@dataclass(frozen=True)
class CoalitionCapture:
    captor_army_id: UUID
    evidence: CaptureEvidence


def eligible(snapshot: CoalitionSnapshot, result: CoalitionResult, army_id: UUID,
             *, kind: str) -> CoalitionCapture | None:
    if kind not in {'development', 'pve', 'raid', 'pvp'}:
        raise ValueError('Unknown battle kind')
    validate_snapshot(snapshot)
    profiles = {**snapshot.military.units, **snapshot.military.defenses}
    attackers = tuple(p.formation for p in prepare_coalition(snapshot.attackers, profiles))
    defenders = tuple(p.formation for p in prepare_coalition(snapshot.defenders, profiles))
    content = json.dumps(snapshot.military.model_dump(), sort_keys=True, separators=(',', ':'))
    if ((result.algorithm, result.seed, result.environment, result.military_content_hash) != (
            ALGORITHM, snapshot.seed, snapshot.environment, hashlib.sha256(content.encode()).hexdigest())
            or tuple(f.initial for f in result.attackers) != attackers
            or tuple(f.initial for f in result.defenders) != defenders
            or result.winner not in {'attacker', 'defender', 'draw'}):
        raise ValueError('Capture requires the matching resolved coalition snapshot')
    outcomes = (*result.attackers, *result.defenders)
    own = next((f for f in outcomes if f.initial.army_id == army_id), None)
    if own is None:
        raise ValueError('Capture requires an actual participating army')
    for formation in outcomes:
        originals = {s.identifier: s for s in formation.initial.side.stacks}
        survivors = {s.identifier: s for s in formation.survivors}
        if len(survivors) != len(formation.survivors) or set(originals) != set(survivors):
            raise ValueError('Capture requires every original formation stack exactly once')
        if type(formation.damage_dealt_milli) is not int or formation.damage_dealt_milli < 0:
            raise ValueError('Invalid coalition contribution')
        for identifier, after in survivors.items():
            before = originals[identifier]
            hp = profiles[before.unit].hp*HP_SCALE
            if (after.unit != before.unit or type(after.count) is not int or type(after.wound_milli) is not int
                    or not 0 <= after.count <= before.count or not 0 <= after.wound_milli < hp
                    or after.count == 0 and after.wound_milli != 0
                    or after.count*hp-after.wound_milli > before.count*hp-before.wound_milli):
                raise ValueError('Invalid coalition capture survivor')
            if kind == 'pvp' and before.unit in snapshot.military.units and identifier != 'unit:'+before.unit:
                raise ValueError('Capture requires actual player formation identities')
    source_side = 'attacker' if own in result.attackers else 'defender'
    if kind != 'pvp' or result.winner in {source_side, 'draw'}:
        return None
    troops = [s for s in own.initial.side.stacks if s.unit in snapshot.military.units]
    if not troops or any(s.count for s in own.survivors if s.unit in snapshot.military.units):
        return None
    opposing = result.defenders if source_side == 'attacker' else result.attackers
    captors = [f for f in opposing if any(s.count for s in f.survivors if s.unit in snapshot.military.units)]
    if not captors:
        return None
    # Actual capped contribution, never raw potential overkill or another ally's
    # damage. Immutable native recording must verify the calculated result.
    captor = min(captors, key=lambda f: (-f.damage_dealt_milli, f.initial.army_id.int))
    return CoalitionCapture(captor.initial.army_id, CaptureEvidence(sum(s.count for s in troops),
        sum(s.count*snapshot.military.units[s.unit].hp*HP_SCALE-s.wound_milli for s in troops),
        sum(s.count*snapshot.military.units[s.unit].manpower for s in troops)))
