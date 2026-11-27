"""Pure physical cargo operations; callers settle time and commit both inventories."""

from app.content import RESOURCE_IDS, scaled
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.outposts.engine import State, capacity, outputs
from app.outposts.rules import OutpostDefinition, OutpostRules


def limit(command_center_level: int) -> int:
    if type(command_center_level) is not int or not 1 <= command_center_level <= 20:
        raise ValueError("Invalid Command Center level")
    return min(10, command_center_level // 2)


def validate_goods(goods: dict[str, int]) -> None:
    if not set(goods) <= set(RESOURCE_IDS) or any(
        type(value) is not int or not 0 <= value <= 10**12 for value in goods.values()
    ):
        raise ValueError("Invalid physical cargo")


def reserves(
    rules: OutpostRules,
    definition: OutpostDefinition,
    food_per_person_hour: int,
    speed: int,
    crew: int,
) -> dict[str, int]:
    if (
        type(speed) is not int
        or speed not in (1, 5, 10)
        or type(crew) is not int
        or not 1 <= crew <= 10
        or type(food_per_person_hour) is not int
        or not 1 <= food_per_person_hour <= 1000
    ):
        raise ValueError("Invalid crew supply rules")
    hours = rules.reserve_real_hours * speed
    return {
        "food": crew * food_per_person_hour * hours,
        "coal": definition.heating_coal_per_hour * 1000 * hours,
    }


def founding_goods(
    rules: OutpostRules, kind: str, food_per_person_hour: int, speed: int
) -> tuple[dict[str, int], dict[str, int]]:
    """Return the consumed module kit and physically deposited startup stocks, in milli."""
    definition = rules.definitions[kind]
    stocks = reserves(rules, definition, food_per_person_hour, speed, rules.crew)
    for resource, amount in definition.inputs_per_hour.items():
        stocks[resource] = stocks.get(resource, 0) + amount * 1000 * rules.startup_input_hours
    if any(amount > definition.capacity * 1000 for amount in stocks.values()):
        raise ValueError("Startup supplies exceed remote storage")
    return ({resource: amount * 1000 for resource, amount in definition.cost.items()}, stocks)


def supply(state: State, definition: OutpostDefinition, cargo: dict[str, int]) -> dict[str, int]:
    """Deposit only whole milli-units that fit; retain unaccepted cargo on the carrier."""
    validate_goods(cargo)
    maximum = capacity(state, definition)
    accepted = {
        r: min(amount, max(0, (maximum - state.stocks[r]) // Q)) for r, amount in cargo.items()
    }
    if any(accepted.values()):
        for resource, amount in accepted.items():
            state.stocks[resource] += amount * Q
            cargo[resource] -= amount
        state.plan = None
    return accepted


def collect(
    state: State,
    rules: OutpostRules,
    food_per_person_hour: int,
    speed: int,
    available_milli: int,
    priority: list[str],
) -> dict[str, int]:
    """Load actual outputs, retaining essential crew reserves and exact residuals."""
    if (
        type(available_milli) is not int
        or available_milli < 0
        or len(priority) != len(RESOURCE_IDS)
        or set(priority) != set(RESOURCE_IDS)
    ):
        raise ValueError("Invalid cargo space/priority")
    definition = rules.definitions[state.kind]
    protected = reserves(rules, definition, food_per_person_hour, speed, state.crew)
    produced = outputs(state, definition)
    loaded: dict[str, int] = {}
    for resource in priority:
        if resource not in produced:
            continue
        amount = min(
            available_milli, max(0, state.stocks[resource] // Q - protected.get(resource, 0))
        )
        if amount:
            loaded[resource] = amount
            available_milli -= amount
    if loaded:
        for resource, amount in loaded.items():
            state.stocks[resource] -= amount * Q
        state.plan = None
    return loaded


def upgrade(
    state: State,
    rules: OutpostRules,
    target_level: int,
    command_center_level: int,
    cargo: dict[str, int],
) -> bool:
    """Consume a delivered module once; stale parallel orders keep their cargo."""
    validate_goods(cargo)
    limit(command_center_level)
    if (
        type(target_level) is not int
        or target_level != state.level + 1
        or target_level > min(rules.maximum_level, command_center_level)
    ):
        return False
    kit = {
        r: scaled(a * 1000, target_level, 155)
        for r, a in rules.definitions[state.kind].cost.items()
    }
    if any(cargo.get(r, 0) < amount for r, amount in kit.items()):
        return False
    for resource, amount in kit.items():
        cargo[resource] -= amount
    state.level = target_level
    state.plan = None
    return True
