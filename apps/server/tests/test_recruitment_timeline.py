import copy

import pytest

from app.content import load_catalog
from app.economy.engine import Building, FACTOR
from app.economy.timeline import WorkOrder, advance_timeline
from app.weather.engine import HOUR_US
from tests.test_economy_engine import city


def training_state(*, condition: int = 1000):
    state = city(productive=False)
    state.automation = False
    state.buildings.append(Building(2, "barracks", 1, 1, condition))
    state.mobilized, state.military_food_per_hour = 3, 900
    order = WorkOrder("training", 2, "barracks", 1, 1, 0, 360_000_000,
                      kind="recruitment", unit="frost_riflemen", count=3)
    return state, order


@pytest.mark.parametrize("speed", [1, 5, 10])
def test_fractional_training_matches_whole_split_and_bounded_replay(speed: int) -> None:
    catalog = load_catalog("military-1")
    whole, order = training_state(condition=333)
    whole.speed = speed
    split, split_order = copy.deepcopy(whole), copy.deepcopy(order)
    bounded, bounded_order = copy.deepcopy(whole), copy.deepcopy(order)
    target = 5 * HOUR_US + 19
    result = advance_timeline(whole, catalog, [order], target)
    for time in (1, 17, 123456789, HOUR_US - 1, HOUR_US, 2 * HOUR_US + 777, target):
        advance_timeline(split, catalog, [split_order], time)
    while bounded.time_us < target:
        advance_timeline(bounded, catalog, [bounded_order], target, max_segments=1)
    assert whole == split == bounded and order == split_order == bounded_order
    assert result.completed and order.completed_us is not None
    assert whole.mobilized == 3 and order.work_residual == 0


def test_unpowered_or_broken_training_resumes_after_simultaneous_repair() -> None:
    catalog = load_catalog("military-1")
    state, order = training_state(condition=0)
    advance_timeline(state, catalog, [order], 100)
    assert order.paused_reason == "facility" and order.remaining_work_us == 360_000_000
    repair = WorkOrder("repair", 2, "barracks", 1, 1, 100, 60_000_000, kind="repair")
    result = advance_timeline(state, catalog, [order, repair], HOUR_US)
    assert result.completed == [("repair", 60_000_100), ("training", 420_000_100)]
    assert order.paused_reason is None


def test_fractional_work_residual_is_preserved_between_short_reads() -> None:
    state, order = training_state(condition=333)
    advance_timeline(state, load_catalog("military-1"), [order], 1)
    assert order.remaining_work_us == 360_000_000 and order.work_residual == 333_000_000
    advance_timeline(state, load_catalog("military-1"), [order], 4)
    assert order.remaining_work_us == 359_999_999 and order.work_residual == 332_000_000
    assert 0 <= order.work_residual < FACTOR


def test_military_upkeep_reserves_cannot_create_resources_or_consume_civilian_protection() -> None:
    state, order = training_state()
    state.automation = True
    state.reserve_hours = 72
    state.speed = 10
    advance_timeline(state, load_catalog("military-1"), [order], 1000)
    assert state.plan is not None and state.plan.military_supply_permille == 0
    assert state.plan.buffers["military_food"].rate == 0
    assert state.plan.buffers["food"].rate > 0
