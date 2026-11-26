"""travel-1: integer route timing and continuously consumed carried supplies."""
from dataclasses import dataclass

from app.combat.engine import Stack
from app.combat.rules import MilitaryCatalog
from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q, ceil_div
from app.exploration.geography import Point, region, route, tile
from app.exploration.rules import ExplorationRules
from app.weather.engine import HOUR_US, weather_at


@dataclass(frozen=True)
class TravelPlan:
    algorithm: str
    points: tuple[Point, ...]
    durations_us: tuple[int, ...]
    turn_index: int
    food_per_hour: int
    fuel_per_hour: int
    cargo_milli: int
    vision: int
    speed: int

    @property
    def duration_us(self) -> int:
        return sum(self.durations_us)

    @property
    def costs(self) -> dict[str, int]:
        return {resource: ceil_div(rate * self.duration_us, HOUR_US)
                for resource, rate in (("food", self.food_per_hour), ("fuel", self.fuel_per_hour))}


def plan_travel(seed: int, rules: ExplorationRules, military: MilitaryCatalog, stacks: tuple[Stack, ...],
                start: Point, target: Point, started_us: int) -> TravelPlan:
    if not stacks or start == target or type(started_us) is not int or started_us < 0:
        raise ValueError("Empty army or invalid journey")
    if (len({s.unit for s in stacks}) != len(stacks)
            or any(s.unit not in military.units or type(s.count) is not int or not 1 <= s.count <= 1_000_000 for s in stacks)):
        raise ValueError("Invalid travelling stack")
    definitions = [military.units[s.unit] for s in stacks]
    if any(d.movement == "rail" for d in definitions):
        raise ValueError("rail_requires_tracks")
    air = all(d.movement == "air" for d in definitions)
    speed, frost = min(d.speed for d in definitions), min(d.frost_resistance for d in definitions)
    outward = route(seed, rules, start, target, air=air)
    points = (*outward, *reversed(outward[:-1]))
    durations = segment_durations(seed, rules, points, speed, frost, air, started_us)
    recon = max(d.recon for d in definitions)
    return TravelPlan("travel-1", tuple(points), durations, len(outward) - 1,
                      sum(s.count * military.units[s.unit].food_per_hour for s in stacks),
                      sum(s.count * military.units[s.unit].fuel_per_hour for s in stacks),
                      sum(s.count * military.units[s.unit].cargo * 1000 for s in stacks),
                      min(4, 2 + recon // 20), speed)


def segment_durations(seed: int, rules: ExplorationRules, points: tuple[Point, ...], speed: int,
                      frost: int, air: bool, started_us: int) -> tuple[int, ...]:
    durations = []
    now = started_us
    for point in points[1:]:
        terrain = 1000 if air else rules.travel_permille[tile(seed, point).terrain]
        cold = max(0, -weather_at(seed, region(point), now).temperature - frost)
        exposure = 1000 + min(1000, cold * 10)
        duration = ceil_div(rules.tile_meters * 3_600_000 * terrain * exposure, speed * 1_000_000)
        durations.append(duration)
        now += duration
    return tuple(durations)


def plan_return(seed: int, rules: ExplorationRules, military: MilitaryCatalog, stacks: tuple[Stack, ...],
                start: Point, home: Point, started_us: int) -> TravelPlan:
    """One-way return; the original dispatch quote remains immutable on Mission."""
    planned = plan_travel(seed, rules, military, stacks, start, home, started_us)
    return TravelPlan(planned.algorithm, planned.points[:planned.turn_index + 1],
                      planned.durations_us[:planned.turn_index], 0, planned.food_per_hour,
                      planned.fuel_per_hour, planned.cargo_milli, planned.vision, planned.speed)


def consume(plan: TravelPlan, supplies: dict[str, int], elapsed_us: int) -> dict[str, int]:
    """Amounts use the same Q numerator as city stock, so refunds retain fractions."""
    if (type(elapsed_us) is not int or elapsed_us < 0 or set(supplies) != {"food", "fuel"}
            or any(type(v) is not int or v < 0 for v in supplies.values())):
        raise ValueError("Invalid mission supplies/time")
    consumed = {resource: rate * elapsed_us * FACTOR
                for resource, rate in (("food", plan.food_per_hour), ("fuel", plan.fuel_per_hour))}
    if any(supplies[resource] < quantity for resource, quantity in consumed.items()):
        raise ValueError("Mission supplies depleted")
    return {resource: supplies[resource] - quantity for resource, quantity in consumed.items()}


def initial_supplies(plan: TravelPlan) -> dict[str, int]:
    if sum(plan.costs.values()) > plan.cargo_milli:
        raise ValueError("mission_cargo_capacity")
    return {resource: amount * Q for resource, amount in plan.costs.items()}
