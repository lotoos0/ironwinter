"""Capture qualification from real deterministic combat, without custody grants."""
from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.combat.engine import Environment, Side, Stack, simulate
from app.combat.snapshot import Snapshot
from app.commanders.capture import CaptureEvidence, eligible, terms
from app.commanders.rules import CaptureRules
from app.content import load_catalog

RULES = CaptureRules(algorithm='commander-capture-1', release_real_hours=24, ransom_credits_per_level=100)


def battle(side='defender', *, strong=200, weak=20):
    military = load_catalog('city-combat-1').military
    small = Side((Stack('unit:frost_riflemen', 'frost_riflemen', weak),))
    large = Side((Stack('unit:heavy_gunners', 'heavy_gunners', strong),))
    attacker, defender = (large, small) if side == 'defender' else (small, large)
    environment = Environment('frozen_plains', -20)
    snapshot = Snapshot(1, 'capture-policy-fixture', military, 74, environment, attacker, defender,
        side, 'Policy force', 'Policy city', 'garrison' if side == 'defender' else 'field')
    return snapshot, simulate(military, attacker, defender, environment, 74)


@pytest.mark.parametrize('side', ['attacker', 'defender'])
def test_actual_annihilated_player_force_qualifies_deterministically(side):
    snapshot, result = battle(side)
    assert result.winner != side and result.winner != 'draw'
    expected = CaptureEvidence(20, 2000000, 20)
    assert eligible(snapshot, result, kind='pvp') == expected
    assert eligible(snapshot, result, kind='pvp') == eligible(snapshot, result, kind='pvp')


@pytest.mark.parametrize('kind', ['development', 'pve', 'raid'])
def test_actual_npc_or_development_annihilation_never_creates_capture(kind):
    snapshot, result = battle()
    assert eligible(snapshot, result, kind=kind) is None


def test_actual_retreat_with_surviving_troops_is_not_capture():
    military = load_catalog('city-combat-1').military
    a = Side((Stack('unit:frost_riflemen', 'frost_riflemen', 40),))
    d = Side((Stack('unit:frost_riflemen', 'frost_riflemen', 20),))
    environment = Environment('frozen_plains', -20)
    snapshot = Snapshot(1, 'capture-policy-fixture', military, 74, environment, a, d,
        'defender', 'Garrison', 'Policy city')
    result = simulate(military, a, d, environment, 74)
    assert result.winner == 'attacker' and any(s.count for s in result.defender_survivors)
    assert eligible(snapshot, result, kind='pvp') is None


@pytest.mark.parametrize('defending', [(), (Stack('building:fortification', 'fortification', 1),)])
def test_empty_armies_or_buildings_alone_do_not_count_as_captured_troops(defending):
    military = load_catalog('city-combat-1').military
    a = Side((Stack('unit:heavy_gunners', 'heavy_gunners', 200),))
    d = Side(defending)
    environment = Environment('frozen_plains', -20)
    snapshot = Snapshot(1, 'capture-policy-fixture', military, 74, environment, a, d,
        'defender', 'Garrison', 'Policy city')
    result = simulate(military, a, d, environment, 74)
    assert result.winner == 'attacker'
    assert eligible(snapshot, result, kind='pvp') is None


def test_actual_structure_only_victor_cannot_take_enemy_custody():
    military = load_catalog('city-combat-1').military
    a = Side((Stack('unit:frost_riflemen', 'frost_riflemen', 1),))
    d = Side((Stack('building:bunker', 'bunker', 100),))
    environment = Environment('frozen_plains', -20)
    snapshot = Snapshot(1, 'capture-policy-fixture', military, 74, environment, a, d,
        'attacker', 'Field force', 'Policy city', 'field')
    result = simulate(military, a, d, environment, 74)
    assert result.winner == 'defender' and not any(s.count for s in result.attacker_survivors)
    assert eligible(snapshot, result, kind='pvp') is None


@pytest.mark.parametrize('winner', ['defender', 'draw'])
def test_victory_or_draw_cannot_capture_own_commander(winner):
    snapshot, result = battle()
    assert eligible(snapshot, replace(result, winner=winner), kind='pvp') is None


@pytest.mark.parametrize('field,value', [('seed', 999), ('military_content_hash', 'wrong'), ('winner', 'unknown')])
def test_mismatched_results_are_rejected(field, value):
    snapshot, result = battle()
    with pytest.raises(ValueError):
        eligible(snapshot, replace(result, **{field: value}), kind='pvp')


@pytest.mark.parametrize('survivors', [(), (Stack('unknown', 'frost_riflemen', 0),),
    (Stack('unit:frost_riflemen', 'frost_riflemen', -1),),
    (Stack('unit:frost_riflemen', 'frost_riflemen', False),),
    (Stack('unit:frost_riflemen', 'frost_riflemen', 21),),
    (Stack('unit:frost_riflemen', 'frost_riflemen', 0, 1),),
    (Stack('unit:frost_riflemen', 'frost_riflemen', 0, 0.0),)])
def test_survivor_forgery_cannot_manufacture_capture(survivors):
    snapshot, result = battle()
    with pytest.raises(ValueError):
        eligible(snapshot, replace(result, defender_survivors=survivors), kind='pvp')


@pytest.mark.parametrize('speed', [1, 5, 10])
def test_release_is_exactly_bounded_real_time_and_ransom_is_fixed_integer_price(speed):
    value = terms(RULES, captured_us=123, speed=speed, level=50, quantity_scale=1000)
    assert value.release_due_us == 123+24*3600*1000000*speed
    assert value.ransom_quantity == 5000000
    assert terms(RULES, captured_us=123, speed=speed, level=1, quantity_scale=1000).ransom_quantity == 100000


@pytest.mark.parametrize('field,value', [('captured_us', True), ('captured_us', -1), ('speed', True),
    ('speed', 2), ('level', 0), ('level', 51), ('level', 1.0), ('quantity_scale', True), ('quantity_scale', 0)])
def test_terms_reject_invalid_or_coerced_quantities(field, value):
    body = dict(captured_us=0, speed=1, level=1, quantity_scale=1000)
    body[field] = value
    with pytest.raises(ValueError):
        terms(RULES, **body)


@pytest.mark.parametrize('field,value', [('release_real_hours', 0), ('release_real_hours', 73),
    ('release_real_hours', True), ('ransom_credits_per_level', 0), ('ransom_credits_per_level', 1.5)])
def test_capture_content_is_strict_and_bounded(field, value):
    body = RULES.model_dump()
    body[field] = value
    with pytest.raises(ValidationError):
        CaptureRules.model_validate(body)
