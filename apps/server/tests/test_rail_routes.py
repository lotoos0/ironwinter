"""Physical connectivity and real integer train travel, without enabling a public rail shortcut."""
from dataclasses import replace
from itertools import permutations
import random

import pytest

from app.combat.engine import Stack
from app.content import load_catalog
from app.exploration.travel import consume, initial_supplies, plan_return, plan_travel
from app.logistics.rail import RailEdge, connected_route, validate_path


def test_connected_tracks_are_required_and_damaged_or_missing_edges_never_teleport():
    edges = [RailEdge((8, 8), (9, 8), 1000), RailEdge((9, 8), (10, 8), 499)]
    with pytest.raises(ValueError, match='rail_requires_tracks'):
        connected_route((8, 8), (10, 8), edges, minimum_condition=500)
    path = connected_route((8, 8), (10, 8), [edges[0], replace(edges[1], condition=500)], minimum_condition=500)
    assert path == ((8, 8), (9, 8), (10, 8))
    assert connected_route((10, 8), (8, 8), [edges[0], replace(edges[1], condition=500)],
                           minimum_condition=500) == tuple(reversed(path))
    with pytest.raises(ValueError, match='rail_requires_tracks'):
        connected_route((8, 8), (10, 8), edges[:1], minimum_condition=1)


def test_equal_length_route_is_stable_across_row_order_and_edge_orientation():
    edges = [RailEdge((1, 1), (2, 1), 1000), RailEdge((2, 1), (2, 2), 1000),
             RailEdge((1, 1), (1, 2), 1000), RailEdge((1, 2), (2, 2), 1000)]
    expected = ((1, 1), (1, 2), (2, 2))
    for ordering in permutations(edges):
        assert connected_route((1, 1), (2, 2), ordering, minimum_condition=1) == expected
        reversed_edges = [RailEdge(e.b, e.a, e.condition) for e in ordering]
        assert connected_route((1, 1), (2, 2), reversed_edges, minimum_condition=1) == expected
    with pytest.raises(ValueError, match='Duplicate'):
        connected_route((1, 1), (2, 2), [*edges, RailEdge((2, 1), (1, 1), 0)], minimum_condition=1)


@pytest.mark.parametrize('points', [((1, 1), (3, 1)), ((1, 1), (2, 2)),
    ((1, 1), (2, 1), (1, 1), (1, 2)), ((True, 1), (2, 1)), ((-1, 1), (0, 1)),
    ((255, 1), (256, 1))])
def test_invalid_edges_and_paths_reject_gaps_diagonals_cycles_and_invalid_coordinates(points):
    if len(points) == 2:
        with pytest.raises(ValueError):
            RailEdge(*points, condition=1000)
    with pytest.raises(ValueError):
        validate_path(points, points[0], points[-1])


def test_real_train_plan_follows_the_tracks_consumes_actual_supplies_and_freezes_return():
    catalog = load_catalog('market-1')
    assert catalog.exploration is not None and catalog.military is not None
    edges = [RailEdge((8, 8), (8, 9), 1000), RailEdge((8, 9), (9, 9), 1000),
             RailEdge((9, 9), (10, 9), 1000), RailEdge((10, 9), (10, 8), 1000)]
    outward = connected_route((8, 8), (10, 8), edges, minimum_condition=500)
    stacks = (Stack('freight', 'freight_train', 1),)
    plan = plan_travel(46, catalog.exploration, catalog.military, stacks,
                       (8, 8), (10, 8), 0, rail_path=outward)
    assert plan.points == (*outward, *reversed(outward[:-1]))
    assert plan.turn_index == 4 and len(plan.durations_us) == 8
    unit = catalog.military.units['freight_train']
    assert plan.speed == unit.speed and plan.cargo_milli == unit.cargo * 1000
    assert plan.food_per_hour == unit.food_per_hour and plan.fuel_per_hour == unit.fuel_per_hour
    # Track timing ignores ordinary terrain, but not weather/exposure or unit speed.
    changed = catalog.exploration.model_copy(update={'travel_permille':
        {terrain: 4000 for terrain in catalog.exploration.travel_permille}})
    assert plan_travel(46, changed, catalog.military, stacks, (8, 8), (10, 8), 0,
                       rail_path=outward).duration_us == plan.duration_us
    exposed_military = catalog.military.model_copy(update={'units': {
        **catalog.military.units, 'freight_train': unit.model_copy(update={'frost_resistance': 0})}})
    exposed = plan_travel(46, catalog.exploration, exposed_military, stacks,
                          (8, 8), (10, 8), 0, rail_path=outward)
    assert exposed.duration_us > plan.duration_us
    for seed in range(25):
        rng = random.Random(seed)
        cuts = sorted({0, plan.duration_us, *(rng.randrange(plan.duration_us) for _ in range(20))})
        supplied = initial_supplies(plan)
        for a, b in zip(cuts, cuts[1:]):
            supplied = consume(plan, supplied, b - a)
        assert supplied == consume(plan, initial_supplies(plan), plan.duration_us)
    homeward = plan_return(46, catalog.exploration, catalog.military, stacks,
        (10, 8), (8, 8), plan.duration_us, rail_path=tuple(reversed(outward)))
    assert homeward.points == tuple(reversed(outward)) and homeward.turn_index == 0
    # Existing public callers cannot obtain trains without trusted infrastructure input.
    with pytest.raises(ValueError, match='rail_requires_tracks'):
        plan_travel(46, catalog.exploration, catalog.military, stacks, (8, 8), (10, 8), 0)
    for invalid in [(Stack('ground', 'supply_crawler', 1),),
                    (*stacks, Stack('air', 'scout_balloon', 1))]:
        with pytest.raises(ValueError, match='rail_only_army_required'):
            plan_travel(46, catalog.exploration, catalog.military, invalid,
                         (8, 8), (10, 8), 0, rail_path=outward)
