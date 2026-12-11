"""Real calculated v2 eligibility; not native legal PvP admission/custody proof."""
from dataclasses import replace
from uuid import UUID

import pytest

from app.combat.coalition import ALGORITHM, Formation, simulate
from app.combat.coalition_snapshot import CoalitionSnapshot
from app.combat.engine import Environment, Side, Stack
from app.commanders.capture import CaptureEvidence
from app.commanders.coalition_capture import eligible
from app.content import load_catalog


def battle(*, attacker_wins=True):
    military = load_catalog('commander-capture-1').military
    def army(n, count, unit):
        return Formation(UUID(int=n), UUID(int=n+10), UUID(int=n+20), Side((Stack('unit:'+unit, unit, count),)))
    attackers = (army(1, 200 if attacker_wins else 5, 'heavy_gunners' if attacker_wins else 'frost_riflemen'),)
    defenders = tuple(army(n, 5 if attacker_wins else 200,
        'frost_riflemen' if attacker_wins else 'heavy_gunners') for n in (2, 3))
    snapshot = CoalitionSnapshot(2, ALGORITHM, 'pure-pvp-capture', military, 74,
        Environment('frozen_plains', -20), attackers, defenders, defenders[0].army_id)
    result = simulate(military, attackers, defenders, snapshot.environment, snapshot.seed)
    assert result.winner == ('attacker' if attacker_wins else 'defender')
    return snapshot, result


def test_each_destroyed_defender_qualifies_only_its_own_troops_not_host_plus_allies():
    snapshot, result = battle()
    for defender in result.defenders:
        capture = eligible(snapshot, result, defender.initial.army_id, kind='pvp')
        assert capture is not None
        assert capture.captor_army_id == result.attackers[0].initial.army_id
        assert capture.evidence == CaptureEvidence(5, 500000, 5)
    assert eligible(snapshot, result, result.attackers[0].initial.army_id, kind='pvp') is None


def test_destroyed_attacker_has_one_actual_surviving_captor_selected_by_owned_credit():
    snapshot, result = battle(attacker_wins=False)
    capture = eligible(snapshot, result, result.attackers[0].initial.army_id, kind='pvp')
    assert capture is not None
    expected = min(result.defenders, key=lambda f: (-f.damage_dealt_milli, f.initial.army_id.int))
    assert capture.captor_army_id == expected.initial.army_id
    assert capture.evidence == CaptureEvidence(5, 500000, 5)


def test_equal_credit_uses_stable_army_identity_and_dead_winner_cannot_take_custody():
    snapshot, result = battle(attacker_wins=False)
    # Explicit selection boundaries; native recording must verify a real result.
    first, second = (replace(f, damage_dealt_milli=250000) for f in result.defenders)
    tied = replace(result, defenders=(first, second))
    capture = eligible(snapshot, tied, result.attackers[0].initial.army_id, kind='pvp')
    assert capture is not None and capture.captor_army_id == UUID(int=2)
    destroyed = replace(first, survivors=tuple(replace(s, count=0, wound_milli=0) for s in first.survivors),
        damage_dealt_milli=500000)
    remaining = replace(result, defenders=(destroyed, second))
    capture = eligible(snapshot, remaining, result.attackers[0].initial.army_id, kind='pvp')
    assert capture is not None and capture.captor_army_id == UUID(int=3)
    none_left = replace(second, survivors=tuple(replace(s, count=0, wound_milli=0) for s in second.survivors))
    assert eligible(snapshot, replace(result, defenders=(destroyed, none_left)),
        result.attackers[0].initial.army_id, kind='pvp') is None


def test_actual_structure_only_winners_cannot_take_a_commander_prisoner():
    snapshot, _ = battle(attacker_wins=False)
    name = next(name for name, profile in snapshot.military.defenses.items() if profile.soft_attack > 0)
    defenders = tuple(replace(f, side=Side((Stack('defense:'+name, name, 100),))) for f in snapshot.defenders)
    snapshot = replace(snapshot, defenders=defenders)
    result = simulate(snapshot.military, snapshot.attackers, snapshot.defenders, snapshot.environment, snapshot.seed)
    assert result.winner == 'defender'
    assert eligible(snapshot, result, result.attackers[0].initial.army_id, kind='pvp') is None


@pytest.mark.parametrize('kind', ['development', 'pve', 'raid'])
def test_non_player_encounters_cannot_grant_coalition_capture(kind):
    snapshot, result = battle()
    assert eligible(snapshot, result, result.defenders[0].initial.army_id, kind=kind) is None


def test_surviving_withdrawn_army_cannot_be_captured_even_on_losing_team():
    snapshot, result = battle()
    source = result.defenders[0]
    # Explicit eligibility boundary, not a claim about a calculated survivor.
    remaining = replace(source, survivors=(Stack('unit:frost_riflemen', 'frost_riflemen', 1, 99999),), withdrawn=True)
    changed = replace(result, defenders=(remaining, result.defenders[1]))
    assert eligible(snapshot, changed, source.initial.army_id, kind='pvp') is None


@pytest.mark.parametrize('field,value', [('seed', 73), ('military_content_hash', '0'*64),
    ('algorithm', 'combat-1'), ('winner', 'invalid')])
def test_mismatched_frozen_result_is_rejected(field, value):
    snapshot, result = battle()
    with pytest.raises(ValueError, match='matching resolved coalition'):
        eligible(snapshot, replace(result, **{field:value}), result.defenders[0].initial.army_id, kind='pvp')


@pytest.mark.parametrize('survivors', [(), (Stack('foreign', 'frost_riflemen', 0),),
    (Stack('unit:frost_riflemen', 'frost_riflemen', 6),), (Stack('unit:frost_riflemen', 'frost_riflemen', 0, 1),)])
def test_invalid_owned_survivor_evidence_cannot_qualify(survivors):
    snapshot, result = battle()
    own = result.defenders[0]
    changed = replace(result, defenders=(replace(own, survivors=survivors), result.defenders[1]))
    with pytest.raises(ValueError):
        eligible(snapshot, changed, own.initial.army_id, kind='pvp')


def test_unrelated_army_and_unknown_kind_cannot_claim_a_capture():
    snapshot, result = battle()
    with pytest.raises(ValueError, match='participating army'):
        eligible(snapshot, result, UUID(int=99), kind='pvp')
    with pytest.raises(ValueError, match='Unknown battle kind'):
        eligible(snapshot, result, result.defenders[0].initial.army_id, kind='unknown')
