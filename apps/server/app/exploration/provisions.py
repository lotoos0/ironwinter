"""Exact carried stocks after battle losses; bounded overload and hunger rules."""
from dataclasses import dataclass, field

from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q, ceil_div


@dataclass
class Provisions:
    food_rate: int
    fuel_rate: int
    cargo_milli: int
    hungry_us: int = 0
    slow: bool = False
    abandoned: dict[str, int] = field(default_factory=dict)  # Q numerators


def consume_carried(state: Provisions, supplies: dict[str,int], elapsed_us: int) -> dict[str,int]:
    if (type(elapsed_us) is not int or elapsed_us<0 or set(supplies)!={"food","fuel"}
            or any(type(v) is not int or v<0 for v in supplies.values())
            or min(state.food_rate,state.fuel_rate,state.cargo_milli,state.hungry_us)<0):
        raise ValueError("Invalid carried supplies")
    demands={"food":state.food_rate*elapsed_us*FACTOR,"fuel":state.fuel_rate*elapsed_us*FACTOR}
    deficit=max(0,demands["food"]-supplies["food"])
    if deficit and state.food_rate:
        state.hungry_us+=ceil_div(deficit,state.food_rate*FACTOR)
    # Exact depletion is already empty at this boundary, including a zero-time
    # stationary departure. The next physical leg cannot use full fuel speed.
    state.slow=bool(state.fuel_rate and demands["fuel"]>=supplies["fuel"])
    return {r:max(0,supplies[r]-demand) for r,demand in demands.items()}


def fit_cargo(state: Provisions, supplies: dict[str,int], goods: dict[str,int], priority: list[str]) -> tuple[dict[str,int],dict[str,int]]:
    """Rations first, then fuel, then integer-milli goods; abandon excess once."""
    room=state.cargo_milli*Q
    kept_supplies={}
    for resource in ("food","fuel"):
        kept=min(supplies[resource],room)
        lost=supplies[resource]-kept
        if lost:
            state.abandoned[resource]=state.abandoned.get(resource,0)+lost
        kept_supplies[resource]=kept
        room-=kept
    kept_goods={}
    for resource in priority:
        amount=goods.get(resource,0)
        kept=min(amount,room//Q)
        if kept:
            kept_goods[resource]=kept
        if amount>kept:
            state.abandoned[resource]=state.abandoned.get(resource,0)+(amount-kept)*Q
        room-=kept*Q
    return kept_supplies,kept_goods
