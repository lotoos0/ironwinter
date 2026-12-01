"""Authored aircraft use physical routes, carried fuel and frozen return rules."""
import random

import pytest

from app.combat.engine import Stack
from app.content import load_catalog
from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q
from app.exploration.travel import (
    TravelModifiers, consume, initial_supplies, plan_return, plan_travel,
)


@pytest.mark.parametrize('unit', ['scout_balloon', 'frosthawk', 'storm_bomber', 'iron_zeppelin'])
def test_authored_aircraft_ignore_ground_costs_but_pay_exact_carried_supplies(unit):
    catalog = load_catalog('rail-1')
    rules, military = catalog.exploration, catalog.military
    assert rules and military
    stacks = (Stack('air', unit, 2),)
    start, target = (18, 18), (21, 20)
    departure = 7_200_000_000
    plan = plan_travel(46, rules, military, stacks, start, target, departure)
    expensive_ground = rules.model_copy(update={
        'travel_permille': dict.fromkeys(rules.travel_permille, 9000),
    })
    assert plan == plan_travel(46, expensive_ground, military, stacks, start, target, departure)
    assert plan.turn_index == 5
    assert plan.points[0] == plan.points[-1] == start
    assert plan.points[plan.turn_index] == target
    assert all(abs(a[0]-b[0]) + abs(a[1]-b[1]) == 1 for a, b in zip(plan.points, plan.points[1:]))
    definition = military.units[unit]
    assert plan.speed == definition.speed
    assert plan.cargo_milli == 2 * definition.cargo * 1000
    assert plan.fuel_per_hour == 2 * definition.fuel_per_hour > 0
    supplies = initial_supplies(plan)
    assert sum(plan.costs.values()) <= plan.cargo_milli
    # Arbitrary worker boundaries must preserve every inventory numerator.
    rng = random.Random(46)
    cuts = sorted({0, plan.duration_us, *[rng.randrange(plan.duration_us) for _ in range(30)]})
    remaining = supplies
    for left, right in zip(cuts, cuts[1:]):
        remaining = consume(plan, remaining, right-left)
    assert remaining == consume(plan, supplies, plan.duration_us)
    for resource, rate in [('food', plan.food_per_hour), ('fuel', plan.fuel_per_hour)]:
        assert supplies[resource] - remaining[resource] == rate * plan.duration_us * FACTOR
        assert 0 <= remaining[resource] < Q
    with pytest.raises(ValueError, match='depleted'):
        consume(plan, {**supplies, 'fuel': 0}, 1)


def test_air_recall_is_physical_one_way_and_keeps_frozen_dispatch_modifiers():
    catalog = load_catalog('rail-1')
    assert catalog.exploration and catalog.military
    stacks = (Stack('air', 'iron_zeppelin', 1),)
    modifiers = TravelModifiers(cargo_permille=200, fuel_reduction_permille=250,
        speed_permille=100, vision_tiles=1, frost_resistance=10)
    outbound = plan_travel(46, catalog.exploration, catalog.military, stacks,
        (18, 18), (22, 20), 0, modifiers=modifiers)
    current = outbound.points[3]
    recalled_us = sum(outbound.durations_us[:3])
    returning = plan_return(46, catalog.exploration, catalog.military, stacks,
        current, (18, 18), recalled_us, modifiers=outbound.modifiers)
    assert returning.points[0] == current and returning.points[-1] == (18, 18)
    assert returning.turn_index == 0
    assert len(returning.durations_us) == len(returning.points)-1
    assert 0 < returning.duration_us < outbound.duration_us
    assert returning.modifiers == modifiers
    assert returning.fuel_per_hour == outbound.fuel_per_hour
    assert returning.cargo_milli == outbound.cargo_milli
    assert all(value > 0 for value in returning.durations_us)


def test_air_support_cannot_make_ground_troops_ignore_terrain():
    catalog = load_catalog('rail-1')
    assert catalog.exploration and catalog.military
    rules, military = catalog.exploration, catalog.military
    mixed = (Stack('ground', 'frost_riflemen', 1), Stack('air', 'scout_balloon', 1))
    slow = rules.model_copy(update={'travel_permille': dict.fromkeys(rules.travel_permille, 9000)})
    base = plan_travel(46, rules, military, mixed, (18, 18), (19, 18), 0)
    delayed = plan_travel(46, slow, military, mixed, (18, 18), (19, 18), 0)
    assert delayed.duration_us > base.duration_us
    assert base.speed == min(military.units[s.unit].speed for s in mixed)
    assert base.fuel_per_hour == military.units['scout_balloon'].fuel_per_hour
