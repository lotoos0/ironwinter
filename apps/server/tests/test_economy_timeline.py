import copy

import pytest

from app.content import load_catalog
from app.economy.engine import Trace, release_plan
from app.economy.timeline import WorkOrder, advance_timeline
from app.weather.engine import HOUR_US
from tests.test_economy_engine import city


def order(identifier: str = "first", *, plot: int = 4, duration: int = HOUR_US // 2) -> WorkOrder:
    return WorkOrder(identifier, plot, "coal_mine", 1, 2, 0, duration)


def test_completion_changes_production_at_its_exact_timestamp() -> None:
    catalog = load_catalog("survival-1")
    state = city(productive=False)
    state.automation = False
    jobs = [order()]
    result = advance_timeline(state, catalog, jobs, HOUR_US)
    assert result.completed == [("first", HOUR_US // 2)]
    assert jobs[0].remaining_work_us == 0 and jobs[0].completed_us == HOUR_US // 2
    assert next(b for b in state.buildings if b.number == 4).level == 1
    assert result.economy.produced["coal"] > 0
    control = city(productive=False)
    control.automation = False
    delayed = [order(duration=HOUR_US)]
    trace = advance_timeline(control, catalog, delayed, HOUR_US)
    assert trace.economy.produced["coal"] == 0
    assert control.time_us == state.time_us


def test_missing_workforce_pauses_then_resumes_without_backdating_work() -> None:
    catalog = load_catalog("survival-1")
    state = city(productive=False)
    state.mobilized = state.population * 60 // 100
    jobs = [order()]
    paused = advance_timeline(state, catalog, jobs, 2 * HOUR_US)
    assert not paused.completed and jobs[0].paused_reason == "workforce"
    assert jobs[0].remaining_work_us == HOUR_US // 2
    release_plan(state, Trace())
    state.mobilized = 0
    resumed = advance_timeline(state, catalog, jobs, 3 * HOUR_US)
    assert resumed.completed == [("first", 2 * HOUR_US + HOUR_US // 2)]
    assert jobs[0].paused_reason is None


@pytest.mark.parametrize("speed", [1, 5, 10])
def test_work_and_survival_replay_identically_across_reads_and_bounded_catchup(speed: int) -> None:
    catalog = load_catalog("survival-1")
    whole = city(speed=speed)
    jobs = [order(duration=HOUR_US // 3), order("second", plot=5, duration=2 * HOUR_US)]
    divided, divided_jobs = copy.deepcopy(whole), copy.deepcopy(jobs)
    bounded, bounded_jobs = copy.deepcopy(whole), copy.deepcopy(jobs)
    target = 20 * HOUR_US + 123
    advance_timeline(whole, catalog, jobs, target)
    for timestamp in (1, HOUR_US // 3, HOUR_US - 1, HOUR_US, 3 * HOUR_US + 19, target):
        advance_timeline(divided, catalog, divided_jobs, timestamp)
    while bounded.time_us < target:
        advance_timeline(bounded, catalog, bounded_jobs, target, max_segments=1)
    assert whole == divided == bounded
    assert jobs == divided_jobs == bounded_jobs


def test_repair_restores_condition_without_upgrading_or_healing_before_completion() -> None:
    catalog = load_catalog("survival-1")
    state = city()
    building = state.buildings[2]
    building.condition = 300
    repair = WorkOrder("repair", 2, building.kind, 1, 1, 0, HOUR_US // 2, kind="repair")
    advance_timeline(state, catalog, [repair], HOUR_US // 2 - 1)
    assert building.condition == 300
    result = advance_timeline(state, catalog, [repair], HOUR_US // 2)
    assert result.completed == [("repair", HOUR_US // 2)]
    assert building.condition == 1000 and building.level == 1 and building.condition_accumulator == 0


def test_oldest_eligible_order_gets_the_only_full_crew() -> None:
    catalog = load_catalog("survival-1")
    state = city(productive=False)
    # Five workers after the generator/civic allocation: one full crew.
    operating = sum(catalog.buildings[b.kind].workforce for b in state.buildings)
    state.mobilized = 60 - operating - catalog.construction.workers_per_job
    state.priorities = ["heating", "food", "civic", "construction", "extraction", "industry"]
    jobs = [order("b", plot=5), order("a")]
    advance_timeline(state, catalog, jobs, HOUR_US // 2)
    assert jobs[1].completed_us == HOUR_US // 2
    assert jobs[0].remaining_work_us == HOUR_US // 2
    advance_timeline(state, catalog, jobs, HOUR_US)
    assert jobs[0].completed_us == HOUR_US


def test_missing_prerequisite_does_not_consume_work() -> None:
    state = city(productive=False)
    job = WorkOrder("steel", 4, "steelworks", 1, 2, 0, HOUR_US)
    result = advance_timeline(state, load_catalog("survival-1"), [job], HOUR_US)
    assert not result.completed and job.paused_reason == "prerequisites"
    assert job.remaining_work_us == HOUR_US
