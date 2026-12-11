"""Host-only loss qualification, never borrowing a provider's casualties."""
import hashlib
import json

from app.combat.coalition import ALGORITHM, CoalitionResult, prepare_coalition
from app.combat.coalition_snapshot import CoalitionSnapshot, validate_snapshot
from app.diplomacy.recovery import HeavyDefeat, defender_loss, qualifies
from app.diplomacy.rules import RecoveryRules


def qualifying_defeat(snapshot: CoalitionSnapshot, result: CoalitionResult, rules: RecoveryRules) -> HeavyDefeat | None:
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
        raise ValueError('Recovery requires the matching resolved coalition snapshot')
    host = next((f for f in result.defenders if f.initial.army_id == snapshot.source_army_id), None)
    if host is None:
        raise ValueError('Coalition recovery requires the actual host defender')
    loss = defender_loss(host.initial.side.stacks, host.survivors, snapshot.military)
    return loss if result.winner == 'attacker' and qualifies(loss, rules) else None
