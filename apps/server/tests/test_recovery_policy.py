"""Deterministic heavy-defeat eligibility; no HTTP claim can grant protection."""
from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.combat.engine import Environment, Side, Stack, simulate
from app.combat.snapshot import Snapshot
from app.content import load_catalog
from app.diplomacy.recovery import HeavyDefeat, qualifying_defeat
from app.diplomacy.rules import RecoveryRules

RULES = RecoveryRules(algorithm='recovery-1', minimum_lost_hp_permille=500, minimum_lost_manpower=10)


def battle(count=20):
    military = load_catalog('diplomacy-1').military
    attacker = Side((Stack('raiders', 'heavy_gunners', 200),))
    defender = Side((Stack('unit:frost_riflemen', 'frost_riflemen', count),))
    environment = Environment('frozen_plains', -20)
    snapshot = Snapshot(1, 'policy-fixture', military, 74, environment, attacker, defender,
                        'defender', 'Garrison', 'Recovery policy city', 'garrison')
    return snapshot, simulate(military, attacker, defender, environment, 74)


@pytest.mark.parametrize('kind', ['raid', 'pvp'])
def test_actual_deterministic_heavy_defeat_qualifies_for_city_defender(kind):
    snapshot, result = battle()
    assert result.winner == 'attacker'
    loss = qualifying_defeat(snapshot, result, RULES, kind=kind)
    assert loss is not None and loss.lost_manpower >= 10
    assert loss.lost_hp_milli * 2 >= loss.initial_hp_milli == 20 * 100 * 1000
    assert loss == qualifying_defeat(snapshot, result, RULES, kind=kind)


@pytest.mark.parametrize('kind,side,army_kind,winner', [
    ('development', 'defender', 'garrison', 'attacker'),
    ('pve', 'attacker', 'field', 'attacker'),
    ('raid', 'attacker', 'garrison', 'attacker'),
    ('pvp', 'defender', 'field', 'attacker'),
    ('raid', 'defender', 'garrison', 'defender'),
    ('raid', 'defender', 'garrison', 'draw'),
])
def test_ineligible_context_and_non_defeats_never_qualify(kind, side, army_kind, winner):
    snapshot, result = battle()
    assert qualifying_defeat(replace(snapshot, source_side=side, army_kind=army_kind),
        replace(result, winner=winner), RULES, kind=kind) is None


def test_exact_half_hp_and_ten_manpower_are_inclusive_without_float_rounding():
    snapshot, result = battle()
    # Explicit result boundaries, not claims about an actually simulated round.
    result = replace(result, defender_survivors=(Stack('unit:frost_riflemen', 'frost_riflemen', 10),))
    assert qualifying_defeat(snapshot, result, RULES, kind='raid') == HeavyDefeat(2000000, 1000000, 10)
    assert qualifying_defeat(snapshot, result, RULES.model_copy(update={'minimum_lost_hp_permille': 501}), kind='raid') is None
    assert qualifying_defeat(snapshot, result, RULES.model_copy(update={'minimum_lost_manpower': 11}), kind='raid') is None
    # Initial wounds reduce the actual denominator; no pristine-HP fabrication.
    wounded = Side((Stack('unit:frost_riflemen', 'frost_riflemen', 20, 1),))
    snapshot = replace(snapshot, defender=wounded)
    result = replace(result, defender_initial=wounded)
    assert qualifying_defeat(snapshot, result, RULES, kind='raid') is None


def test_small_sacrifice_even_when_totally_destroyed_cannot_purchase_recovery():
    snapshot, result = battle(1)
    assert result.winner == 'attacker'
    assert qualifying_defeat(snapshot, result, RULES, kind='raid') is None


def test_survivor_evidence_cannot_heal_an_existing_wound():
    snapshot, result = battle()
    wounded = Side((Stack('unit:frost_riflemen', 'frost_riflemen', 20, 1),))
    snapshot = replace(snapshot, defender=wounded)
    result = replace(result, defender_initial=wounded,
        defender_survivors=(Stack('unit:frost_riflemen', 'frost_riflemen', 20, 0),))
    with pytest.raises(ValueError, match='cannot heal'):
        qualifying_defeat(snapshot, result, RULES, kind='raid')


def test_destroyed_buildings_without_troop_casualties_do_not_qualify():
    snapshot, _ = battle()
    name = next(iter(snapshot.military.defenses))
    defender = Side((Stack('defense:'+name, name, 5),))
    result = simulate(snapshot.military, snapshot.attacker, defender, snapshot.environment, snapshot.seed)
    snapshot = replace(snapshot, defender=defender)
    assert qualifying_defeat(snapshot, result, RULES, kind='raid') is None


@pytest.mark.parametrize('survivors', [(),
    (Stack('foreign', 'frost_riflemen', 0),),
    (Stack('unit:frost_riflemen', 'heavy_gunners', 0),),
    (Stack('unit:frost_riflemen', 'frost_riflemen', 21),),
    (Stack('unit:frost_riflemen', 'frost_riflemen', True),),
    (Stack('unit:frost_riflemen', 'frost_riflemen', 0, 1),),
    (Stack('unit:frost_riflemen', 'frost_riflemen', 1, -1),),
    (Stack('unit:frost_riflemen', 'frost_riflemen', 1), Stack('unit:frost_riflemen', 'frost_riflemen', 1)),
])
def test_malformed_survivor_evidence_is_rejected(survivors):
    snapshot, result = battle()
    with pytest.raises(ValueError):
        qualifying_defeat(snapshot, replace(result, defender_survivors=survivors), RULES, kind='raid')


@pytest.mark.parametrize('field,value', [('seed', 73), ('military_content_hash', '0'*64),
    ('environment', Environment('frozen_plains', -19)), ('winner', 'unknown'), ('attacker_initial', Side(()))])
def test_result_must_match_frozen_snapshot(field, value):
    snapshot, result = battle()
    with pytest.raises(ValueError):
        qualifying_defeat(snapshot, replace(result, **{field: value}), RULES, kind='raid')


@pytest.mark.parametrize('field,value', [('minimum_lost_hp_permille', 0), ('minimum_lost_hp_permille', 1001),
    ('minimum_lost_hp_permille', True), ('minimum_lost_manpower', 0), ('minimum_lost_manpower', 1.5),
    ('minimum_lost_manpower', '10'), ('algorithm', 'unvalidated')])
def test_strict_versioned_thresholds_reject_unbounded_or_coerced_inputs(field, value):
    with pytest.raises(ValidationError):
        RecoveryRules.model_validate({**RULES.model_dump(), field: value})
