"""Remote stock conservation and restart semantics, without database fixtures."""

from copy import deepcopy
from dataclasses import asdict
import json
import random

import pytest
from pydantic import ValidationError

from app.content import Catalog, RESOURCE_IDS, catalog_id, load_catalog
from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q
from app.outposts.engine import Budget, State, advance, capacity, outputs
from app.outposts.rules import KINDS, OutpostRules
from app.outposts.operations import collect, founding_goods, limit, supply, upgrade
from app.outposts.snapshot import decode, encode
from app.weather.engine import HOUR_US


def rules() -> OutpostRules:
    definitions = {}
    for kind in sorted(KINDS):
        definitions[kind] = {
            "cost": {"steel": 30, "components": 8},
            "inputs_per_hour": {"oil": 25}
            if kind == "logistics"
            else {"steel": 8}
            if kind == "research"
            else {},
            "outputs_per_hour": {"coal": 180, "ore": 100}
            if kind == "mining"
            else {"oil": 80}
            if kind == "oil"
            else {"credits": 4}
            if kind == "military"
            else {"fuel": 20}
            if kind == "logistics"
            else {"components": 2}
            if kind == "research"
            else {"food": 60},
            "deposits": ["coal", "ore"] if kind == "mining" else ["oil"] if kind == "oil" else [],
            "terrains": ["dead_cities"]
            if kind == "research"
            else ["thermal_valleys"]
            if kind == "thermal"
            else [],
            "capacity": 12000 if kind == "logistics" else 4000,
            "vision": 4 if kind == "military" else 1,
            "heating_coal_per_hour": 0 if kind == "thermal" else 4,
        }
    return OutpostRules.model_validate(
        {
            "algorithm": "outpost-1",
            "crew": 4,
            "crew_bulk_milli": 10000,
            "reserve_real_hours": 24,
            "startup_input_hours": 4,
            "maximum_level": 20,
            "definitions": definitions,
        }
    )


def stocked(kind: str, *, level: int = 1, start: int = 0) -> State:
    return State(
        91,
        0,
        start,
        kind,
        "coal" if kind == "mining" else "oil" if kind == "oil" else None,
        level,
        4,
        {r: 500_000 * Q for r in RESOURCE_IDS},
    )


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_exact_conservation_and_json_restart_independent_of_chunking(kind: str) -> None:
    definition = rules().definitions[kind]
    state = stocked(kind, level=3, start=HOUR_US // 7)
    # A non-hour-aligned founding time must not create extra hourly output.
    initial = state.stocks.copy()
    assert advance(state, definition, 200, HOUR_US // 2) is False
    assert state.plan is not None
    budget = state.plan
    assert advance(state, definition, 200, HOUR_US) is False
    assert state.stocks == {r: initial[r] + budget.net[r] for r in RESOURCE_IDS}
    for resource, rate in outputs(state, definition).items():
        produced = rate * (budget.end_us - budget.start_us) * budget.factor
        utility = (
            4 * 200 * (budget.end_us - budget.start_us) * FACTOR
            if resource == "food"
            else min(
                initial["coal"],
                definition.heating_coal_per_hour
                * 1000
                * (budget.end_us - budget.start_us)
                * FACTOR,
            )
            if resource == "coal"
            else 0
        )
        assert state.stocks[resource] - initial[resource] == produced - utility
    whole = deepcopy(state)
    target = 96 * HOUR_US + 1234567
    assert not advance(whole, definition, 200, target)
    rng = random.Random(91)
    while state.time_us < target:
        until = min(target, state.time_us + rng.randint(1, HOUR_US))
        advance(state, definition, 200, until)
        # Actual JSON loses dataclass identity; reconstruct the persisted plan.
        snapshot = json.loads(json.dumps(asdict(state)))
        plan_data = snapshot.pop("plan")
        state = State(**snapshot, plan=Budget(**plan_data) if plan_data else None)
    assert state == whole
    assert all(0 <= amount <= capacity(state, definition) for amount in state.stocks.values())


def test_recipe_uses_one_factor_and_does_not_spend_essential_food_or_coal_twice() -> None:
    definition = rules().definitions["logistics"]
    state = stocked("logistics")
    state.stocks["oil"] = 1000 * Q + 12345
    initial = state.stocks.copy()
    advance(state, definition, 200, HOUR_US)
    assert (initial["oil"] - state.stocks["oil"]) * 20 == (
        state.stocks["fuel"] - initial["fuel"]
    ) * 25
    assert state.stocks["food"] == initial["food"] - 800 * Q
    assert state.stocks["coal"] == initial["coal"] - 4000 * Q
    assert state.stocks["oil"] >= 0


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_empty_and_full_storage_never_underflows_or_overflows(kind: str) -> None:
    definition = rules().definitions[kind]
    for level in (1, 20):
        for full in (False, True):
            state = stocked(kind, level=level)
            maximum = capacity(state, definition)
            state.stocks = {r: maximum if full else 0 for r in RESOURCE_IDS}
            initial = state.stocks.copy()
            while advance(state, definition, 200, 300 * HOUR_US, max_segments=7):
                assert state.time_us < 300 * HOUR_US
            assert all(0 <= amount <= maximum for amount in state.stocks.values())
            if not full and kind != "thermal":
                assert state.stocks == initial
            if not full and kind == "thermal":
                assert state.stocks["food"] > 0


def test_starved_crew_pauses_production_and_resupply_resumes_at_intervention() -> None:
    definition = rules().definitions["research"]
    state = stocked("research")
    state.stocks["food"] = 0
    original = state.stocks["components"]
    advance(state, definition, 200, HOUR_US // 2)
    assert state.stocks["components"] == original and state.crew == 4
    state.stocks["food"] += 10_000 * Q
    state.plan = None  # A real supply event settles first, then releases the old budget.
    advance(state, definition, 200, HOUR_US)
    assert state.stocks["components"] > original


def test_deposit_selects_one_real_mining_output() -> None:
    definition = rules().definitions["mining"]
    for deposit in ("coal", "ore"):
        state = stocked("mining")
        state.deposit = deposit
        assert set(outputs(state, definition)) == {deposit}
    state.deposit = "oil"
    with pytest.raises(ValueError, match="Invalid outpost"):
        advance(state, definition, 200, HOUR_US)


def test_invalid_checkpoint_is_rejected_before_mutating_stock() -> None:
    definition = rules().definitions["military"]
    for invalid in (
        Budget(0, 0, {}, 0, 0, 0),
        Budget(0, HOUR_US, dict.fromkeys(RESOURCE_IDS, -(10**100)), 0, 0, 0),
    ):
        state = stocked("military")
        state.plan = invalid
        original = deepcopy(state)
        with pytest.raises(ValueError, match="budget"):
            advance(state, definition, 200, HOUR_US)
        assert state == original


def test_optional_rules_preserve_old_catalog_hashes_and_validate_references() -> None:
    catalog = load_catalog("expeditions-1")
    assert catalog_id(catalog) == "e5ebd10cb2e67d6c636cf4a84ee01cb62ae0ba188d01667ab2716eb0afda9055"
    data = catalog.model_dump(exclude_unset=True)
    data["outposts"] = rules().model_dump()
    assert Catalog.model_validate(data).outposts is not None
    data["outposts"]["definitions"]["research"]["inputs_per_hour"] = {"secret": 1}
    with pytest.raises(ValidationError, match="Unknown outpost resource"):
        Catalog.model_validate(data)
    data = catalog.model_dump(exclude_unset=True)
    data["outposts"] = rules().model_dump()
    data.pop("npc")
    with pytest.raises(ValidationError, match="shared NPC"):
        Catalog.model_validate(data)


@pytest.mark.parametrize("mutation", ["missing", "geography", "quantity", "recipe", "deposit"])
def test_invalid_authored_outpost_rules(mutation: str) -> None:
    data = rules().model_dump()
    definitions = data["definitions"]
    if mutation == "missing":
        del definitions["thermal"]
    elif mutation == "geography":
        definitions["research"]["terrains"] = ["unknown"]
    elif mutation == "quantity":
        definitions["oil"]["cost"]["steel"] = -1
    elif mutation == "recipe":
        definitions["logistics"]["outputs_per_hour"] = {"oil": 20}
    else:
        definitions["mining"]["deposits"] = []
    with pytest.raises(ValidationError):
        OutpostRules.model_validate(data)


@pytest.mark.parametrize("speed", [1, 5, 10])
def test_foundation_reserves_scale_both_costs_and_consumption(speed: int) -> None:
    authored = rules()
    for kind, definition in authored.definitions.items():
        kit, stocks = founding_goods(authored, kind, 200, speed)
        assert kit == {"steel": 30000, "components": 8000}
        assert stocks["food"] == 4 * 200 * 24 * speed
        assert stocks["coal"] == definition.heating_coal_per_hour * 1000 * 24 * speed
        assert sum(stocks.values()) <= definition.capacity * 1000
    assert [limit(level) for level in (1, 2, 3, 4, 19, 20)] == [0, 1, 1, 2, 9, 10]


def test_delivery_collection_and_upgrade_preserve_every_fraction_and_stale_cargo() -> None:
    authored = rules()
    definition = authored.definitions["mining"]
    state = stocked("mining")
    maximum = capacity(state, definition)
    state.stocks["coal"] = maximum - 7 * Q - 99
    advance(state, definition, 200, 123)
    assert decode(json.loads(json.dumps(encode(state.plan)))) == state.plan
    before = state.stocks.copy()
    cargo = {"coal": 100, "food": 0}
    accepted = supply(state, definition, cargo)
    expected = (maximum - before["coal"]) // Q
    assert accepted["coal"] == expected and cargo["coal"] == 100 - expected
    assert state.stocks["coal"] - before["coal"] == accepted["coal"] * Q
    assert state.plan is None
    advance(state, definition, 200, HOUR_US // 2)
    before = state.stocks.copy()
    loaded = collect(state, authored, 200, 10, 10**9, list(RESOURCE_IDS))
    assert set(loaded) == {"coal"}  # A mining post cannot launder delivered steel as output.
    assert before["coal"] - state.stocks["coal"] == loaded["coal"] * Q
    assert state.stocks["coal"] >= 960_000 * Q
    assert state.stocks["coal"] % Q == before["coal"] % Q
    kit = {"steel": 46500, "components": 12400}
    old_stocks = state.stocks.copy()
    assert not upgrade(state, authored, 2, 1, kit)
    assert kit == {"steel": 46500, "components": 12400}
    assert upgrade(state, authored, 2, 2, kit)
    assert kit == {"steel": 0, "components": 0} and state.level == 2
    assert state.stocks == old_stocks
    another_kit = {"steel": 46500, "components": 12400}
    assert not upgrade(state, authored, 2, 2, another_kit)
    assert another_kit == {"steel": 46500, "components": 12400}


def test_noop_cargo_operations_cannot_replan_for_free_production() -> None:
    authored = rules()
    state = stocked("mining")
    advance(state, authored.definitions["mining"], 200, 10)
    original = deepcopy(state)
    assert supply(state, authored.definitions["mining"], {"food": 0}) == {"food": 0}
    assert collect(state, authored, 200, 1, 0, list(RESOURCE_IDS)) == {}
    assert state == original
    for cargo in ({"secret": 1}, {"steel": -1}, {"steel": True}):
        with pytest.raises(ValueError):
            supply(state, authored.definitions["mining"], cargo)
    for snapshot in ({"algorithm": "outpost-1"}, {**encode(state.plan), "factor": True}):
        with pytest.raises(ValueError):
            decode(snapshot)
