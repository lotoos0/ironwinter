"""Real travel geometry, post-hold weather and fixed-point provisions; no battles."""
from dataclasses import replace

import pytest

from app.combat.engine import Stack
from app.content import load_catalog
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.travel import TravelModifiers, consume, initial_supplies, plan_patrol, plan_travel


def plans(unit, seconds=3600):
    catalog = load_catalog('commander-capture-1')
    modifiers = TravelModifiers(cargo_permille=100, fuel_reduction_permille=100, speed_permille=50, frost_resistance=5)
    rail = tuple((x, 18) for x in range(18, 24)) if catalog.military.units[unit].movement == 'rail' else None
    args = (46, catalog.exploration, catalog.military, (Stack('paid', unit, 1),), (18, 18), (23, 18), 0)
    return (plan_travel(*args, modifiers=modifiers, rail_path=rail),
        plan_patrol(*args, seconds, maximum_patrol_seconds=86400, modifiers=modifiers, rail_path=rail))


@pytest.mark.parametrize('unit', ['frost_riflemen', 'scout_balloon', 'freight_train'])
def test_patrol_wait_is_on_the_actual_target_and_all_provisions_cover_full_return(unit):
    ordinary, patrol = plans(unit)
    turn = ordinary.turn_index
    assert patrol.points == ordinary.points and patrol.algorithm == ordinary.algorithm
    assert patrol.modifiers == ordinary.modifiers and patrol.vision == ordinary.vision
    assert patrol.durations_us[:turn] == ordinary.durations_us[:turn]
    assert patrol.points[turn] == (23, 18) and patrol.durations_us[turn] > 3600*1_000_000
    assert all(a != b for a, b in zip(patrol.points, patrol.points[1:]))
    assert patrol.duration_us > ordinary.duration_us
    supplies = initial_supplies(patrol)
    after_hold = consume(patrol, supplies, sum(patrol.durations_us[:turn])+3600*1_000_000)
    after_return = consume(patrol, after_hold, patrol.duration_us-sum(patrol.durations_us[:turn])-3600*1_000_000)
    assert all(0 <= amount < Q for amount in after_return.values())
    assert ordinary.costs['food'] < patrol.costs['food']


@pytest.mark.parametrize('unit', ['frost_riflemen', 'scout_balloon', 'freight_train'])
def test_zero_patrol_preserves_the_original_trip_exactly(unit):
    ordinary, patrol = plans(unit, 0)
    assert patrol == ordinary


def test_long_patrol_reserves_real_cargo_and_cannot_create_free_wait():
    ordinary, patrol = plans('scout_balloon', 86400)
    assert sum(ordinary.costs.values()) <= ordinary.cargo_milli
    assert sum(patrol.costs.values()) > patrol.cargo_milli
    with pytest.raises(ValueError, match='mission_cargo_capacity'):
        initial_supplies(patrol)
    # Independent capacity boundary: exactly enough payload succeeds; one less
    # fails without changing the route, duration or conserved supply quantities.
    exact = replace(patrol, cargo_milli=sum(patrol.costs.values()))
    assert sum(initial_supplies(exact).values()) == exact.cargo_milli*Q
    with pytest.raises(ValueError, match='mission_cargo_capacity'):
        initial_supplies(replace(exact, cargo_milli=exact.cargo_milli-1))


def test_return_motion_uses_weather_after_patrol_rather_than_extending_old_timing():
    ordinary, patrol = plans('freight_train', 86400)
    old_return = ordinary.durations_us[ordinary.turn_index:]
    new_return = (patrol.durations_us[patrol.turn_index]-86400*1_000_000,
        *patrol.durations_us[patrol.turn_index+1:])
    assert new_return != old_return


@pytest.mark.parametrize('seconds,maximum', [(True, 3600), (False, 3600), (-1, 3600), (3601, 3600),
    (1.5, 3600), (1, True), (1, -1), (1, 86401)])
def test_patrol_bounds_reject_implicit_bools_fractions_and_unbounded_wait(seconds, maximum):
    catalog = load_catalog('commander-capture-1')
    with pytest.raises(ValueError, match='interception_patrol_bounds'):
        plan_patrol(46, catalog.exploration, catalog.military, (Stack('unit', 'frost_riflemen', 1),),
            (18, 18), (23, 18), 0, seconds, maximum_patrol_seconds=maximum)


def test_train_patrol_cannot_fallback_over_a_gap_or_load_road_escort():
    catalog = load_catalog('commander-capture-1')
    args = (46, catalog.exploration, catalog.military)
    with pytest.raises(ValueError, match='rail_requires_tracks'):
        plan_patrol(*args, (Stack('train', 'freight_train', 1),), (18, 18), (23, 18), 0, 60,
            maximum_patrol_seconds=3600)
    with pytest.raises(ValueError):
        plan_patrol(*args, (Stack('train', 'freight_train', 1),), (18, 18), (23, 18), 0, 60,
            maximum_patrol_seconds=3600, rail_path=((18, 18), (23, 18)))
    with pytest.raises(ValueError, match='rail_only_army_required'):
        plan_patrol(*args, (Stack('train', 'freight_train', 1), Stack('escort', 'frost_riflemen', 1)),
            (18, 18), (23, 18), 0, 60, maximum_patrol_seconds=3600,
            rail_path=tuple((x, 18) for x in range(18, 24)))
