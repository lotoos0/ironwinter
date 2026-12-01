"""Physical field-supply meetings and inventory exchange, without world access."""
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import islice
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.geography import Point
from app.exploration.travel import TravelPlan, initial_supplies


class FieldSupplyRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['field-supply-1']
    maximum_rendezvous_steps: int = Field(ge=1, le=64)
    maximum_wait_seconds: int = Field(ge=0, le=86400)
    maximum_goods_milli: int = Field(ge=1, le=1_000_000_000)


@dataclass(frozen=True)
class Arrival:
    step: int
    point: Point
    at_us: int

    def __post_init__(self) -> None:
        if (type(self.step) is not int or self.step < 0 or type(self.at_us) is not int or self.at_us < 0
                or len(self.point) != 2 or any(type(c) is not int or not 0 <= c < 256 for c in self.point)):
            raise ValueError('Invalid field-supply arrival')


@dataclass(frozen=True)
class Rendezvous:
    recipient: Arrival
    courier: TravelPlan


def validate_goods(goods: dict[str, int], maximum: int) -> None:
    if (type(maximum) is not int or maximum < 1 or not goods or not set(goods) <= {'food', 'fuel'}
            or any(type(v) is not int or v < 0 for v in goods.values())
            or not 0 < sum(goods.values()) <= maximum):
        raise ValueError('Invalid field-supply goods')


def rendezvous(rules: FieldSupplyRules, arrivals: Iterable[Arrival], started_us: int,
               goods: dict[str, int], planner: Callable[[Point, int, int], TravelPlan]) -> Rendezvous:
    """Select the first reachable fixed meeting within the versioned work bound.

    planner must include the paid approach wait and actual return weather, as
    plan_rendezvous does. No target is chased or retargeted after dispatch.
    """
    validate_goods(goods, rules.maximum_goods_milli)
    if type(started_us) is not int or started_us < 0:
        raise ValueError('Invalid field-supply departure')
    previous_time, previous_step = started_us, -1
    for arrival in islice(arrivals, rules.maximum_rendezvous_steps):
        if arrival.at_us <= previous_time or arrival.step < previous_step:
            raise ValueError('Field-supply arrivals must be chronological')
        previous_time, previous_step = arrival.at_us, arrival.step
        try:
            plan = planner(arrival.point, arrival.at_us, rules.maximum_wait_seconds * 1_000_000)
        except ValueError as error:
            if str(error) in {'rendezvous_unreachable', 'rendezvous_wait_limit'}:
                continue
            raise
        if plan.points[plan.turn_index] != arrival.point or started_us + sum(plan.durations_us[:plan.turn_index]) != arrival.at_us:
            raise ValueError('Courier plan does not reach the fixed meeting')
        try:
            initial_supplies(plan)
        except ValueError as error:
            if str(error) == 'mission_cargo_capacity':
                continue
            raise
        if sum(goods.values()) + sum(plan.costs.values()) <= plan.cargo_milli:
            return Rendezvous(arrival, plan)
    raise ValueError('field_supply_no_rendezvous')


def exchange(goods: dict[str, int], supplies: dict[str, int], capacity_milli: int,
             occupied_milli: int) -> dict[str, int]:
    """Transfer whole milli-units, preserving recipient stock fractions exactly.

    Only provision space remaining after all existing cargo may be filled.
    Nothing is displaced; unaccepted goods remain on the physical courier.
    """
    validate_goods(goods, 1_000_000_000)
    if (set(supplies) != {'food', 'fuel'} or any(type(v) is not int or v < 0 for v in supplies.values())
            or type(capacity_milli) is not int or type(occupied_milli) is not int
            or not 0 <= occupied_milli <= capacity_milli):
        raise ValueError('Invalid field-supply recipient inventory')
    room = (capacity_milli - occupied_milli) * Q - sum(supplies.values())
    if room < 0:
        raise ValueError('Field-supply recipient exceeds capacity')
    accepted = {}
    for resource in ('food', 'fuel'):
        quantity = min(goods.get(resource, 0), room // Q)
        accepted[resource] = quantity
        room -= quantity * Q
    for resource, quantity in accepted.items():
        supplies[resource] += quantity * Q
        if quantity:
            goods[resource] -= quantity
    return accepted
