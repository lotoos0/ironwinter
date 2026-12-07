"""Deterministic capture eligibility/terms; no custody or money is granted here.

The application must bind a real losing assigned commander and surviving enemy
owner to the actual authorized PvP encounter, then persist custody atomically.
No currently selectable catalog enables this policy yet.
"""
import hashlib
import json
from dataclasses import dataclass

from app.combat.engine import BattleResult, HP_SCALE, prepare
from app.combat.snapshot import Snapshot
from app.commanders.rules import CaptureRules

HOUR_US = 3_600_000_000


@dataclass(frozen=True)
class CaptureEvidence:
    initial_units: int
    initial_hp_milli: int
    lost_manpower: int


@dataclass(frozen=True)
class CaptureTerms:
    release_due_us: int
    ransom_quantity: int


def terms(rules: CaptureRules, *, captured_us: int, speed: int, level: int,
          quantity_scale: int) -> CaptureTerms:
    if (type(captured_us) is not int or captured_us < 0 or type(speed) is not int or speed not in {1, 5, 10}
            or type(level) is not int or not 1 <= level <= 50
            or type(quantity_scale) is not int or not 1 <= quantity_scale <= 1000000):
        raise ValueError('Invalid capture clock, fixed speed, level or quantity scale')
    return CaptureTerms(captured_us+rules.release_real_hours*HOUR_US*speed,
        level*rules.ransom_credits_per_level*quantity_scale)


def eligible(snapshot: Snapshot, result: BattleResult, *, kind: str) -> CaptureEvidence | None:
    """Only a lost PvP army with all actual troops destroyed can be captured.

    A surviving enemy troop force must be able to take custody. Retreats with
    surviving troops, buildings alone, NPC/development battles and draws do not
    qualify. Snapshot consistency is not proof of actual owned battle provenance.
    """
    if kind not in {'development', 'pve', 'raid', 'pvp'}:
        raise ValueError('Unknown battle kind')
    content = json.dumps(snapshot.military.model_dump(), sort_keys=True, separators=(',', ':'))
    if (type(snapshot.version) is not int or snapshot.version != 1
            or type(snapshot.seed) is not int or snapshot.seed < 0
            or snapshot.source_side not in {'attacker', 'defender'}
            or snapshot.army_kind not in {'field', 'garrison'}
            or result.algorithm != snapshot.military.combat.algorithm
            or result.military_content_hash != hashlib.sha256(content.encode()).hexdigest()
            or result.seed != snapshot.seed or result.environment != snapshot.environment
            or result.attacker_initial != snapshot.attacker or result.defender_initial != snapshot.defender
            or result.winner not in {'attacker', 'defender', 'draw'}):
        raise ValueError('Capture requires the matching resolved battle snapshot')
    profiles = {**snapshot.military.units, **snapshot.military.defenses}
    for before_side, after_side in [(snapshot.attacker, result.attacker_survivors),
                                    (snapshot.defender, result.defender_survivors)]:
        prepare(before_side, profiles)
        originals = {stack.identifier: stack for stack in before_side.stacks}
        if len({s.identifier for s in after_side}) != len(after_side) or set(originals) != {s.identifier for s in after_side}:
            raise ValueError('Capture requires every original stack exactly once')
        for after in after_side:
            before = originals[after.identifier]
            hp = profiles[before.unit].hp*HP_SCALE
            if (after.unit != before.unit or type(after.count) is not int or type(after.wound_milli) is not int
                    or not 0 <= after.count <= before.count or not 0 <= after.wound_milli < hp
                    or after.count == 0 and after.wound_milli != 0
                    or after.count*hp-after.wound_milli > before.count*hp-before.wound_milli):
                raise ValueError('Invalid capture battle survivor')
            if before.unit in snapshot.military.units and kind == 'pvp' and not before.identifier.startswith('unit:'):
                raise ValueError('Capture requires actual player troop identities')
    if kind != 'pvp' or result.winner in {snapshot.source_side, 'draw'}:
        return None
    initial = snapshot.attacker.stacks if snapshot.source_side == 'attacker' else snapshot.defender.stacks
    own = result.attacker_survivors if snapshot.source_side == 'attacker' else result.defender_survivors
    enemy = result.defender_survivors if snapshot.source_side == 'attacker' else result.attacker_survivors
    troops = [s for s in initial if s.unit in snapshot.military.units]
    if (not troops or any(s.count for s in own if s.unit in snapshot.military.units)
            or not any(s.count for s in enemy if s.unit in snapshot.military.units)):
        return None
    return CaptureEvidence(sum(s.count for s in troops),
        sum(s.count*snapshot.military.units[s.unit].hp*HP_SCALE-s.wound_milli for s in troops),
        sum(s.count*snapshot.military.units[s.unit].manpower for s in troops))
