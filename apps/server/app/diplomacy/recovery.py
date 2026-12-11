"""Heavy city-defeat qualification from server-resolved combat, not loss claims.

This policy grants no protection itself. Its caller must use an eligible actual
battle, persist the result and once-only receipt under the world transaction.
It deliberately does not enable PvP or change any retained world's rules.
"""
import hashlib
import json
from dataclasses import dataclass

from app.combat.engine import BattleResult, HP_SCALE, Stack, prepare
from app.combat.snapshot import Snapshot
from app.combat.rules import MilitaryCatalog
from app.diplomacy.rules import RecoveryRules


@dataclass(frozen=True)
class HeavyDefeat:
    initial_hp_milli: int
    lost_hp_milli: int
    lost_manpower: int


def qualifying_defeat(snapshot: Snapshot, result: BattleResult, rules: RecoveryRules,
                      *, kind: str) -> HeavyDefeat | None:
    if kind not in {'development', 'pve', 'raid', 'pvp'}:
        raise ValueError('Unknown battle kind')
    content = json.dumps(snapshot.military.model_dump(), sort_keys=True, separators=(',', ':'))
    if (snapshot.version != 1 or snapshot.source_side not in {'attacker', 'defender'}
            or snapshot.army_kind not in {'garrison', 'field'}
            or result.military_content_hash != hashlib.sha256(content.encode('utf-8')).hexdigest()
            or result.algorithm != snapshot.military.combat.algorithm or result.seed != snapshot.seed
            or result.environment != snapshot.environment or result.attacker_initial != snapshot.attacker
            or result.defender_initial != snapshot.defender or result.winner not in {'attacker', 'defender', 'draw'}):
        raise ValueError('Recovery requires the matching resolved battle snapshot')
    profiles = {**snapshot.military.units, **snapshot.military.defenses}
    # Reuse actual combat input validation, including bounded integer wounds,
    # unique units/identifiers and known profiles; no float or negative HP.
    prepare(snapshot.attacker, profiles)
    prepare(snapshot.defender, profiles)
    loss = defender_loss(snapshot.defender.stacks, result.defender_survivors, snapshot.military)
    if (kind not in {'raid', 'pvp'} or snapshot.source_side != 'defender' or snapshot.army_kind != 'garrison'
            or result.winner != 'attacker' or not qualifies(loss, rules)):
        return None
    return loss


def defender_loss(stacks: tuple[Stack, ...], survivors: tuple[Stack, ...], military: MilitaryCatalog) -> HeavyDefeat:
    profiles = {**military.units, **military.defenses}
    initial = {s.identifier: s for s in stacks}
    remaining = {s.identifier: s for s in survivors}
    if len(initial) != len(stacks) or len(remaining) != len(survivors) or set(remaining) != set(initial):
        raise ValueError('Recovery requires one result for every original defender stack')
    initial_hp = lost_hp = lost_manpower = 0
    for identifier, before in initial.items():
        after = remaining[identifier]
        if (after.unit != before.unit or type(after.count) is not int or type(after.wound_milli) is not int
                or not 0 <= after.count <= before.count
                or not 0 <= after.wound_milli < profiles[before.unit].hp * HP_SCALE
                or (after.count == 0 and after.wound_milli != 0)):
            raise ValueError('Invalid surviving defender stack')
        before_hp, after_hp = health(before, profiles[before.unit].hp), health(after, profiles[before.unit].hp)
        if after_hp > before_hp:
            raise ValueError('A battle cannot heal defender hit points')
        if before.unit in military.units:
            if not identifier.startswith('unit:'):
                raise ValueError('Recovery requires player unit identities')
            initial_hp += before_hp
            lost_hp += before_hp - after_hp
            lost_manpower += (before.count - after.count) * military.units[before.unit].manpower
    return HeavyDefeat(initial_hp, lost_hp, lost_manpower)


def qualifies(loss: HeavyDefeat, rules: RecoveryRules) -> bool:
    return bool(loss.initial_hp_milli and loss.lost_manpower >= rules.minimum_lost_manpower
        and loss.lost_hp_milli * 1000 >= loss.initial_hp_milli * rules.minimum_lost_hp_permille)


def health(stack: Stack, hp: int) -> int:
    return stack.count * hp * HP_SCALE - stack.wound_milli
