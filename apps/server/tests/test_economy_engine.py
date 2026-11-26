"""Deterministic fixed-point survival tests; these do not need database connections."""
import copy
import hashlib
import json
import random
from pathlib import Path
from time import perf_counter

import pytest

from app.content import RESOURCE_IDS, SECTORS, canonical, catalog_id, load_catalog
from pydantic import ValidationError
from app.economy.engine import (
    Building, INVENTORY_DENOMINATOR as Q, State, Trace, advance, release_plan,
)
from app.weather.engine import HOUR_US, forecast, fronts_at, weather_at
from app.economy.snapshot import export_snapshot, restore_snapshot


def warm_region(seed: int = 1) -> int:
    return next(region for region in range(64) if weather_at(seed, region, 0).temperature == -20)


def city(*, speed: int = 1, productive: bool = True) -> State:
    catalog = load_catalog("survival-1")
    buildings = [Building(0, "generator", 1, 1), Building(1, "command_center", 1, 1)]
    if productive:
        buildings += [Building(2, "coal_mine", 1, 1), Building(3, "greenhouse", 1, 1)]
    return State(0, {r: amount * 1000 * Q for r, amount in catalog.starting_resources.items()},
                 buildings, seed=1, region=warm_region(), speed=speed)


def assert_accounting(state: State, initial: dict[str, int], trace: Trace) -> None:
    for resource in RESOURCE_IDS:
        assert state.total(resource) == initial[resource] + trace.produced[resource] - trace.consumed[resource], resource
        assert state.stocks[resource] >= 0
        assert state.plan is not None and state.stocks[resource] <= state.plan.capacities[resource]
        ledger_delta = sum(delta for (_, r), delta in trace.ledger.items() if r == resource)
        assert state.stocks[resource] // Q - initial[resource] // Q == ledger_delta


def test_legacy_catalog_hash_is_unchanged_and_survival_catalog_is_distinct() -> None:
    path = Path("game-data/catalog-v1.json")
    if not path.exists():
        path = Path(__file__).resolve().parents[3] / "game-data/catalog-v1.json"
    original = json.loads(path.read_text(encoding="utf-8"))
    assert catalog_id(load_catalog()) == hashlib.sha256(canonical(original).encode()).hexdigest()
    survival = load_catalog("survival-1")
    assert survival.survival is not None and len(survival.buildings) == 13
    assert catalog_id(survival) != catalog_id(load_catalog())


def test_full_hour_production_and_upkeep_are_exact_and_ledger_conserves_reservations() -> None:
    state = city()
    state.automation = False
    before = {r: state.total(r) for r in RESOURCE_IDS}
    trace = advance(state, load_catalog("survival-1"), HOUR_US)
    assert state.total("coal") == (5_000_000 + 250_000 - 84_000) * Q
    assert state.total("food") == (2_000_000 + 100_000 - 20_000) * Q
    assert state.total("credits") == (500_000 + 5000) * Q
    assert_accounting(state, before, trace)


def test_recipe_inputs_and_outputs_remain_coupled_at_depletion() -> None:
    state = city()
    state.automation = False
    state.stocks["ore"], state.stocks["steel"] = 100_000 * Q, 0
    state.buildings += [Building(4, "steelworks", 1, 1), Building(5, "workshop", 1, 1),
                        Building(6, "power_plant", 1, 1)]
    before = {r: state.total(r) for r in RESOURCE_IDS}
    trace = advance(state, load_catalog("survival-1"), 3 * HOUR_US)
    assert trace.produced["steel"] * 5 == trace.consumed["ore"] * 4
    assert trace.produced["components"] * 4 == trace.consumed["steel"]
    assert 19_990 * Q <= trace.produced["components"] <= 20_000 * Q
    assert_accounting(state, before, trace)


def test_storage_saturation_stops_output_without_consuming_unneeded_inputs() -> None:
    state = city()
    state.automation = False
    state.buildings += [Building(4, "refinery", 1, 1)]
    state.stocks["fuel"] = 19_999_000 * Q
    state.stocks["oil"] = 100_000 * Q
    before = {r: state.total(r) for r in RESOURCE_IDS}
    trace = advance(state, load_catalog("survival-1"), 2 * HOUR_US)
    assert state.stocks["fuel"] <= 20_000_000 * Q
    assert trace.produced["fuel"] < 1001 * Q
    assert trace.produced["fuel"] * 5 == trace.consumed["oil"] * 4
    assert state.stocks["oil"] > 98_000 * Q
    assert_accounting(state, before, trace)


@pytest.mark.parametrize("speed", [1, 5, 10])
def test_online_queries_and_offline_catchup_have_identical_state(speed: int) -> None:
    catalog = load_catalog("survival-1")
    offline = city(speed=speed)
    offline.buildings += [Building(4, "iron_mine", 1, 2), Building(5, "steelworks", 1, 2),
                         Building(6, "workshop", 1, 2), Building(7, "heating_station", 1, 2)]
    online = copy.deepcopy(offline)
    advance(offline, catalog, 30 * HOUR_US)
    generator = random.Random(7921 + speed)
    times = sorted({generator.randrange(1, 30 * HOUR_US) for _ in range(150)})
    for target in [*times, 30 * HOUR_US]:
        advance(online, catalog, target)
    assert online == offline


@pytest.mark.parametrize("speed", [1, 5, 10])
def test_automation_preserves_a_starter_without_overnight_input(speed: int) -> None:
    state = city(speed=speed, productive=False)
    initial = {r: state.total(r) for r in RESOURCE_IDS}
    trace = advance(state, load_catalog("survival-1"), 8 * speed * HOUR_US)
    assert state.population >= 95
    assert state.morale >= 700
    assert all(b.condition >= 900 for b in state.buildings)
    assert state.total("food") > 0 and state.total("coal") > 0
    assert_accounting(state, initial, trace)


def test_empty_cold_city_can_recover_through_manual_mining_and_later_weather() -> None:
    state = city()
    state.stocks["food"] = state.stocks["coal"] = 0
    state.population, state.morale = 25, 200
    state.buildings[2].condition = 600
    trace = advance(state, load_catalog("survival-1"), 72 * HOUR_US)
    assert state.total("coal") > 0 and state.total("food") > 0
    assert state.population >= 20
    assert trace.produced["coal"] > 0 and trace.produced["food"] > 0
    assert state.plan is not None
    assert sum(state.plan.workers.values()) <= state.population * 60 // 100


def test_bounded_catchup_does_not_skip_hours_or_duplicate_effects() -> None:
    catalog = load_catalog("survival-1")
    whole, bounded = city(speed=5), city(speed=5)
    advance(whole, catalog, 48 * HOUR_US)
    calls = 0
    while bounded.time_us < 48 * HOUR_US:
        before = bounded.time_us
        trace = advance(bounded, catalog, 48 * HOUR_US, max_segments=3)
        assert bounded.time_us > before and trace.segments <= 3
        calls += 1
    assert calls > 1 and bounded == whole


def test_external_state_change_releases_only_unused_utility_reserves() -> None:
    catalog = load_catalog("survival-1")
    state = city()
    initial = {r: state.total(r) for r in RESOURCE_IDS}
    first = advance(state, catalog, HOUR_US // 2)
    release = Trace()
    release_plan(state, release)
    assert state.plan is None
    for resource in RESOURCE_IDS:
        assert state.total(resource) == initial[resource] + first.produced[resource] - first.consumed[resource]
    state.setting = 2
    state.buildings[0].level = 2
    advance(state, catalog, HOUR_US)
    assert state.plan is not None and state.plan.setting in {1, 2}


def test_moving_fronts_forecasts_and_weather_replay() -> None:
    assert fronts_at(912, 0) != fronts_at(912, 3 * HOUR_US)
    assert fronts_at(912, 0) == fronts_at(912, 0)
    for seed in range(5):
        for region in range(64):
            current = weather_at(seed, region, 14 * HOUR_US)
            assert -70 <= current.temperature <= -20
            for prediction in forecast(seed, region, 14 * HOUR_US):
                actual = weather_at(seed, region, prediction.game_us).temperature
                assert abs(prediction.predicted_temperature - actual) <= prediction.uncertainty


def test_invalid_priorities_and_backward_time_are_rejected() -> None:
    state = city()
    state.priorities = [*SECTORS, "heating"]
    with pytest.raises(ValueError, match="priorities"):
        advance(state, load_catalog("survival-1"), HOUR_US)
    state.priorities = list(SECTORS)
    with pytest.raises(ValueError, match="time"):
        advance(state, load_catalog("survival-1"), -1)


def test_catalog_rejects_production_cycles_and_impossible_building_prerequisites() -> None:
    from app.content import Catalog
    data = load_catalog("survival-1").model_dump(exclude_unset=True)
    data["buildings"]["oil_derrick"]["economy"]["recipe"]["inputs_per_hour"] = {"fuel": 1000}
    with pytest.raises(ValidationError, match="Cyclic production"):
        Catalog.model_validate(data)
    data = load_catalog("survival-1").model_dump(exclude_unset=True)
    data["buildings"]["steelworks"]["requires"]["command_center"] = 999
    with pytest.raises(ValidationError, match="Invalid prerequisite"):
        Catalog.model_validate(data)


def test_generated_cities_conserve_resources_and_do_not_depend_on_query_partition() -> None:
    catalog = load_catalog("survival-1")
    generator = random.Random(927415)
    optional = sorted(set(catalog.buildings) - {"generator", "command_center"})
    for example in range(75):
        state = city(productive=False, speed=generator.choice([1, 5, 10]))
        state.seed, state.region = generator.randrange(10000), generator.randrange(64)
        state.population = generator.randrange(20, 101)
        state.mobilized = generator.randrange(state.population * 60 // 100 + 1)
        state.automation = bool(generator.randrange(2))
        state.reserve_hours = generator.choice([1, 6, 24])
        state.buildings[0].level = generator.randrange(1, 4)
        state.setting = generator.randrange(1, state.buildings[0].level + 1)
        state.priorities = generator.sample(list(SECTORS), len(SECTORS))
        for number, kind in enumerate(generator.sample(optional, generator.randrange(3, 11)), start=2):
            state.buildings.append(Building(number, kind, generator.randrange(1, 4),
                                            generator.randrange(1, 4), generator.randrange(100, 1001)))
        state.stocks = {r: generator.randrange(0, 2_000_000) * Q + generator.randrange(Q) for r in RESOURCE_IDS}
        initial = {r: state.total(r) for r in RESOURCE_IDS}
        divided = copy.deepcopy(state)
        trace = advance(state, catalog, 12 * HOUR_US)
        assert_accounting(state, initial, trace)
        for target in [HOUR_US // 7, 3 * HOUR_US + 19, 8 * HOUR_US - 1, 12 * HOUR_US]:
            advance(divided, catalog, target)
        assert divided == state, f"Generated city example {example}"


def test_thirty_day_offline_example_finishes_without_per_second_iteration() -> None:
    state = city(speed=10)
    started = perf_counter()
    trace = advance(state, load_catalog("survival-1"), 30 * 24 * HOUR_US)
    elapsed = perf_counter() - started
    assert state.time_us == 30 * 24 * HOUR_US and trace.hours == 720
    assert trace.segments < 5000
    print(f"30-day single-city offline example: {trace.segments} segments in {elapsed:.3f}s")


def test_json_checkpoint_preserves_large_integer_residuals_and_future_replay() -> None:
    catalog = load_catalog("survival-1")
    uninterrupted = city(speed=10)
    uninterrupted.stocks["coal"] += 1234567890123456789
    advance(uninterrupted, catalog, 3 * HOUR_US + 37)
    payload = json.loads(json.dumps(export_snapshot(uninterrupted, catalog)))
    assert payload["state"]["stocks"]["coal"] > 2**53
    restored = restore_snapshot(payload, catalog)
    assert restored == uninterrupted
    advance(restored, catalog, 24 * HOUR_US)
    advance(uninterrupted, catalog, 24 * HOUR_US)
    assert restored == uninterrupted
    payload["state"]["stocks"]["coal"] = 12.25
    with pytest.raises(ValidationError):
        restore_snapshot(payload, catalog)
    payload["catalog_id"] = "wrong-content-version"
    with pytest.raises(ValueError, match="Incompatible"):
        restore_snapshot(payload, catalog)


def test_starter_overnight_regression_all_regions_and_server_speeds() -> None:
    catalog = load_catalog("survival-1")
    for speed in (1, 5, 10):
        for region in range(64):
            state = city(speed=speed, productive=False)
            state.seed, state.region = 912, region
            advance(state, catalog, 8 * speed * HOUR_US)
            assert state.population >= 95, (speed, region, "population")
            assert state.morale >= 700, (speed, region, "morale")
            assert min(b.condition for b in state.buildings) >= 900, (speed, region, "condition")
            assert state.total("coal") > 0 and state.total("food") > 0


def test_emergency_refuge_does_not_overheat_in_mild_weather_or_heat_without_fuel() -> None:
    catalog = load_catalog("survival-1")
    state = city(speed=10, productive=False)
    advance(state, catalog, 1)
    assert state.plan is not None and state.plan.emergency
    assert state.plan.core_temperature <= 1000
    empty = city(productive=False)
    empty.stocks["coal"] = 0
    advance(empty, catalog, 1)
    assert empty.plan is not None and empty.plan.core_temperature < 0
