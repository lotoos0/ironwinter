"""Canonical-hour remote production with exact stocks and committable budgets."""

from dataclasses import dataclass

from app.content import RESOURCE_IDS, scaled
from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q
from app.outposts.rules import OutpostDefinition
from app.weather.engine import HOUR_US, weather_at


@dataclass(frozen=True)
class Budget:
    start_us: int
    end_us: int
    net: dict[str, int]
    factor: int
    rations_permille: int
    heating_permille: int


@dataclass
class State:
    seed: int
    region: int
    time_us: int
    kind: str
    deposit: str | None
    level: int
    crew: int
    stocks: dict[str, int]
    plan: Budget | None = None


def outputs(state: State, definition: OutpostDefinition) -> dict[str, int]:
    return {
        r: scaled(a * 1000, state.level, 125)
        for r, a in definition.outputs_per_hour.items()
        if state.kind != "mining" or r == state.deposit
    }


def capacity(state: State, definition: OutpostDefinition) -> int:
    return scaled(definition.capacity * 1000, state.level, 125) * Q


def plan(state: State, definition: OutpostDefinition, food_per_person_hour: int) -> Budget:
    end = (state.time_us // HOUR_US + 1) * HOUR_US
    duration = end - state.time_us
    food_need = state.crew * food_per_person_hour * duration * FACTOR
    coal_need = definition.heating_coal_per_hour * 1000 * duration * FACTOR
    spent_coal = min(state.stocks["coal"], coal_need)
    heat = spent_coal * 1000 // coal_need if coal_need else 1000
    outdoor = weather_at(state.seed, state.region, state.time_us // HOUR_US * HOUR_US).temperature
    indoor = max(0, outdoor + 50) if state.kind == "thermal" else outdoor + 40 * heat // 1000
    cold_factor = max(100, min(1000, 1000 - max(0, 10 - indoor) * 20)) * FACTOR // 1000
    produced = outputs(state, definition)
    self_feeding = (
        state.kind == "thermal"
        and produced.get("food", 0) * cold_factor >= state.crew * food_per_person_hour * FACTOR
    )
    spent_food = food_need if self_feeding else min(state.stocks["food"], food_need)
    rations = spent_food * 1000 // food_need
    factor = cold_factor * rations // 1000
    utility = {"food": spent_food, "coal": spent_coal}
    inputs = {r: scaled(a * 1000, state.level, 125) for r, a in definition.inputs_per_hour.items()}
    for resource, rate in inputs.items():
        available = max(0, state.stocks[resource] - utility.get(resource, 0))
        factor = min(factor, available // (rate * duration))
    maximum = capacity(state, definition)
    for resource, rate in produced.items():
        room = maximum - state.stocks[resource] + utility.get(resource, 0)
        factor = min(factor, max(0, room) // (rate * duration))
    net = {
        r: produced.get(r, 0) * duration * factor
        - inputs.get(r, 0) * duration * factor
        - utility.get(r, 0)
        for r in RESOURCE_IDS
    }
    if any(not 0 <= state.stocks[r] + net[r] <= maximum for r in RESOURCE_IDS):
        raise RuntimeError("Outpost budget violates resource bounds")
    return Budget(state.time_us, end, net, factor, rations, heat)


def advance(
    state: State,
    definition: OutpostDefinition,
    food_per_person_hour: int,
    target_us: int,
    *,
    max_segments: int = 128,
) -> bool:
    """Return pending; partial time advancement is durable, never a skipped hour."""
    if (
        type(target_us) is not int
        or type(state.time_us) is not int
        or not 0 <= state.time_us <= target_us
        or type(max_segments) is not int
        or max_segments < 1
        or type(state.crew) is not int
        or not 1 <= state.crew <= 10
        or type(food_per_person_hour) is not int
        or not 1 <= food_per_person_hour <= 1000
        or type(state.level) is not int
        or not 1 <= state.level <= 20
        or state.kind not in {"mining", "oil", "military", "logistics", "research", "thermal"}
        or type(state.region) is not int
        or not 0 <= state.region < 64
        or (definition.deposits and state.deposit not in definition.deposits)
        or set(state.stocks) != set(RESOURCE_IDS)
    ):
        raise ValueError("Invalid outpost state/time")
    maximum = capacity(state, definition)
    if any(type(v) is not int or not 0 <= v <= maximum for v in state.stocks.values()):
        raise ValueError("Invalid outpost state/time")
    if state.plan is not None:
        budget = state.plan
        if (
            not 0 <= budget.start_us <= state.time_us < budget.end_us
            or budget.end_us != (budget.start_us // HOUR_US + 1) * HOUR_US
            or set(budget.net) != set(RESOURCE_IDS)
            or any(type(v) is not int for v in budget.net.values())
            or not 0 <= budget.factor <= FACTOR
            or not 0 <= budget.rations_permille <= 1000
            or not 0 <= budget.heating_permille <= 1000
        ):
            raise ValueError("Invalid persisted outpost budget")
        duration = budget.end_us - budget.start_us
        elapsed = state.time_us - budget.start_us
        if any(
            not 0 <= state.stocks[r] + net - net * elapsed // duration <= maximum
            for r, net in budget.net.items()
        ):
            raise ValueError("Persisted outpost budget exceeds storage")
    for _ in range(max_segments):
        if state.time_us >= target_us:
            return False
        if state.plan is None:
            state.plan = plan(state, definition, food_per_person_hour)
        budget = state.plan
        until = min(target_us, budget.end_us)
        duration = budget.end_us - budget.start_us
        before, after = state.time_us - budget.start_us, until - budget.start_us
        for resource, total in budget.net.items():
            state.stocks[resource] += total * after // duration - total * before // duration
        state.time_us = until
        if until == budget.end_us:
            state.plan = None
    return state.time_us < target_us
