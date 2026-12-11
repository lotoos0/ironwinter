"""Pure host-only recovery; foreign casualty totals never qualify the city."""
from dataclasses import replace
from uuid import UUID

import pytest

from app.combat.coalition import ALGORITHM, Formation, simulate
from app.combat.coalition_snapshot import CoalitionSnapshot
from app.combat.engine import Environment, Side, Stack
from app.content import load_catalog
from app.diplomacy.coalition_recovery import qualifying_defeat
from app.diplomacy.recovery import HeavyDefeat
from app.diplomacy.rules import RecoveryRules

RULES = RecoveryRules(algorithm='recovery-1', minimum_lost_hp_permille=500, minimum_lost_manpower=10)


def battle(host=20, ally=40, wound=0):
    military = load_catalog('commander-capture-1').military
    environment = Environment('frozen_plains', -20)
    def formation(n, side):
        return Formation(UUID(int=n), UUID(int=n+10), UUID(int=n+20), side)
    attacker = formation(1, Side((Stack('raiders', 'heavy_gunners', 200),)))
    garrison = formation(2, Side((Stack('unit:frost_riflemen', 'frost_riflemen', host, wound),)))
    provider = formation(3, Side((Stack('unit:frost_riflemen', 'frost_riflemen', ally),)))
    snapshot = CoalitionSnapshot(2, ALGORITHM, 'pure-recovery-fixture', military, 74, environment,
        (attacker,), (garrison, provider), garrison.army_id)
    result = simulate(military, snapshot.attackers, snapshot.defenders, environment, snapshot.seed)
    assert result.winner == 'attacker'
    return snapshot, result


def test_actual_coalition_defeat_counts_only_host_hp_and_manpower():
    for wound in (0, 1):
        snapshot, result = battle(wound=wound)
        host = next(f for f in result.defenders if f.initial.army_id == snapshot.source_army_id)
        remaining = host.survivors[0]
        # A defeated formation can withdraw alive. Compare actual owned HP,
        # not an assumption that team defeat means every troop was destroyed.
        initial = 20*100*1000-wound
        assert qualifying_defeat(snapshot, result, RULES) == HeavyDefeat(initial,
            initial-(remaining.count*100*1000-remaining.wound_milli), 20-remaining.count)


def test_large_ally_sacrifice_cannot_qualify_small_host_garrison():
    snapshot, result = battle(host=1, ally=40)
    assert qualifying_defeat(snapshot, result, RULES) is None


@pytest.mark.parametrize('winner', ['defender', 'draw'])
def test_host_losses_do_not_qualify_without_actual_city_defeat(winner):
    snapshot, result = battle()
    # Explicit eligibility boundary, not a claim about a calculated winner.
    assert qualifying_defeat(snapshot, replace(result, winner=winner), RULES) is None


@pytest.mark.parametrize('field,value', [('seed', 73), ('military_content_hash', '0'*64),
    ('algorithm', 'combat-1'), ('environment', Environment('frozen_plains', -19)), ('winner', 'invalid')])
def test_qualification_rejects_mismatched_frozen_result(field, value):
    snapshot, result = battle()
    with pytest.raises(ValueError, match='matching resolved coalition'):
        qualifying_defeat(snapshot, replace(result, **{field: value}), RULES)


def test_moved_host_identity_or_altered_native_roster_is_rejected():
    snapshot, result = battle()
    with pytest.raises(ValueError, match='actual host defender'):
        qualifying_defeat(replace(snapshot, source_army_id=snapshot.attackers[0].army_id), result, RULES)
    with pytest.raises(ValueError, match='matching resolved coalition'):
        qualifying_defeat(snapshot, replace(result, defenders=result.defenders[::-1]), RULES)


def test_per_host_thresholds_and_malformed_survivor_are_not_hidden_by_allies():
    snapshot, result = battle()
    assert qualifying_defeat(snapshot, result, RULES.model_copy(update={'minimum_lost_manpower': 21})) is None
    host = next(f for f in result.defenders if f.initial.army_id == snapshot.source_army_id)
    changed = replace(host, survivors=())
    with pytest.raises(ValueError, match='every original defender'):
        qualifying_defeat(snapshot, replace(result, defenders=tuple(
            changed if f == host else f for f in result.defenders)), RULES)
