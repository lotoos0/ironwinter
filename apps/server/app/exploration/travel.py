"""travel-1: integer route timing and continuously consumed carried supplies."""
from dataclasses import dataclass, field, replace

from app.combat.engine import Stack
from app.combat.rules import MilitaryCatalog
from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q, ceil_div
from app.exploration.geography import Point, region, route, tile
from app.exploration.rules import ExplorationRules
from app.weather.engine import HOUR_US, weather_at


@dataclass(frozen=True)
class TravelModifiers:
    """Frozen dispatch capabilities; never read live research during a mission."""
    cargo_permille: int = 0
    fuel_reduction_permille: int = 0
    speed_permille: int = 0
    vision_tiles: int = 0
    frost_resistance: int = 0

    def __post_init__(self) -> None:
        caps = {"cargo_permille": 500, "fuel_reduction_permille": 300, "speed_permille": 300,
                "vision_tiles": 2, "frost_resistance": 20}
        if any(type(value) is not int or not (-200 if name == "speed_permille" else 0) <= value <= caps[name] for name, value in vars(self).items()):
            raise ValueError("Invalid travel modifiers")

    def cargo(self, base_milli: int) -> int:
        return base_milli * (1000 + self.cargo_permille) // 1000

    def fuel(self, base_milli: int) -> int:
        return ceil_div(base_milli * (1000 - self.fuel_reduction_permille), 1000)

    def vision(self, base: int) -> int:
        return min(6, base + self.vision_tiles)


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
    modifiers: TravelModifiers = field(default_factory=TravelModifiers)

    @property
    def duration_us(self) -> int:
        return sum(self.durations_us)

    @property
    def costs(self) -> dict[str, int]:
        return {resource: ceil_div(rate * self.duration_us, HOUR_US)
                for resource, rate in (("food", self.food_per_hour), ("fuel", self.fuel_per_hour))}


def plan_travel(seed: int, rules: ExplorationRules, military: MilitaryCatalog, stacks: tuple[Stack, ...],
                start: Point, target: Point, started_us: int, *, modifiers: TravelModifiers | None = None,
                rail_path: tuple[Point, ...] | None = None) -> TravelPlan:
    if not stacks or start == target or type(started_us) is not int or started_us < 0:
        raise ValueError("Empty army or invalid journey")
    if (len({s.unit for s in stacks}) != len(stacks)
            or any(s.unit not in military.units or type(s.count) is not int or not 1 <= s.count <= 1_000_000 for s in stacks)):
        raise ValueError("Invalid travelling stack")
    definitions = [military.units[s.unit] for s in stacks]
    modifiers = modifiers or TravelModifiers()
    rail = any(d.movement == "rail" for d in definitions)
    if rail and rail_path is None:
        raise ValueError("rail_requires_tracks")
    if rail_path is not None:
        from app.logistics.rail import validate_path
        if not rail or any(d.movement != "rail" for d in definitions):
            raise ValueError("rail_only_army_required")
        validate_path(rail_path, start, target)
    air = all(d.movement == "air" for d in definitions)
    speed, frost = min(d.speed for d in definitions), min(d.frost_resistance for d in definitions)
    outward = rail_path if rail_path is not None else route(seed, rules, start, target, air=air)
    points = (*outward, *reversed(outward[:-1]))
    durations = segment_durations(seed, rules, points, speed, frost + modifiers.frost_resistance,
                                   air, started_us, speed_permille=modifiers.speed_permille, rail=rail)
    recon = max(d.recon for d in definitions)
    return TravelPlan("rail-travel-1" if rail else "travel-1", tuple(points), durations, len(outward) - 1,
                      sum(s.count * military.units[s.unit].food_per_hour for s in stacks),
                      modifiers.fuel(sum(s.count * military.units[s.unit].fuel_per_hour for s in stacks)),
                      modifiers.cargo(sum(s.count * military.units[s.unit].cargo * 1000 for s in stacks)),
                      modifiers.vision(min(4, 2 + recon // 20)), speed, modifiers)


def segment_durations(seed: int, rules: ExplorationRules, points: tuple[Point, ...], speed: int,
                      frost: int, air: bool, started_us: int, *, speed_permille: int = 0,
                      rail: bool = False) -> tuple[int, ...]:
    durations = []
    now = started_us
    for point in points[1:]:
        terrain = 1000 if air or rail else rules.travel_permille[tile(seed, point).terrain]
        cold = max(0, -weather_at(seed, region(point), now).temperature - frost)
        exposure = 1000 + min(1000, cold * 10)
        duration = ceil_div(rules.tile_meters * 3_600_000 * terrain * exposure * 1000,
                            speed * 1_000_000 * (1000 + speed_permille))
        durations.append(duration)
        now += duration
    return tuple(durations)


def plan_return(seed: int, rules: ExplorationRules, military: MilitaryCatalog, stacks: tuple[Stack, ...],
                start: Point, home: Point, started_us: int, *, modifiers: TravelModifiers | None = None,
                rail_path: tuple[Point, ...] | None = None) -> TravelPlan:
    """One-way return; the original dispatch quote remains immutable on Mission."""
    planned = plan_travel(seed, rules, military, stacks, start, home, started_us,
                          modifiers=modifiers, rail_path=rail_path)
    return TravelPlan(planned.algorithm, planned.points[:planned.turn_index + 1],
                      planned.durations_us[:planned.turn_index], 0, planned.food_per_hour,
                      planned.fuel_per_hour, planned.cargo_milli, planned.vision, planned.speed, planned.modifiers)


def plan_rendezvous(seed: int, rules: ExplorationRules, military: MilitaryCatalog, stacks: tuple[Stack, ...],
                    start: Point, target: Point, started_us: int, rendezvous_us: int, *,
                    maximum_wait_us: int,
                    modifiers: TravelModifiers | None = None,
                    rail_path: tuple[Point, ...] | None = None) -> TravelPlan:
    """Reach a fixed meeting at its timestamp, paying for the approach wait.

    The last outward stage includes any wait on approach. Return weather starts
    at the actual meeting, rather than at an earlier natural arrival. Existing
    travel-1/rail-travel-1 plans and their immutable payloads remain unchanged.
    """
    if (type(rendezvous_us) is not int or rendezvous_us < 0
            or type(maximum_wait_us) is not int or maximum_wait_us < 0):
        raise ValueError('Invalid rendezvous timestamp')
    planned = plan_travel(seed, rules, military, stacks, start, target, started_us,
        modifiers=modifiers, rail_path=rail_path)
    outward = planned.durations_us[:planned.turn_index]
    wait = rendezvous_us - started_us - sum(outward)
    if wait < 0:
        raise ValueError('rendezvous_unreachable')
    if wait > maximum_wait_us:
        raise ValueError('rendezvous_wait_limit')
    definitions = [military.units[s.unit] for s in stacks]
    returning = segment_durations(seed, rules, planned.points[planned.turn_index:], planned.speed,
        min(d.frost_resistance for d in definitions) + planned.modifiers.frost_resistance,
        all(d.movement == 'air' for d in definitions), rendezvous_us,
        speed_permille=planned.modifiers.speed_permille, rail=planned.algorithm == 'rail-travel-1')
    return replace(planned, durations_us=(*outward[:-1], outward[-1] + wait, *returning))


def plan_patrol(seed: int, rules: ExplorationRules, military: MilitaryCatalog, stacks: tuple[Stack, ...],
                start: Point, target: Point, started_us: int, patrol_seconds: int, *,
                maximum_patrol_seconds: int, modifiers: TravelModifiers | None = None,
                rail_path: tuple[Point, ...] | None = None) -> TravelPlan:
    """Reserve approach, stationary patrol and actual post-patrol return costs.

    Geometry/algorithm stay compatible with ordinary road/air/rail plans. The
    first return stage contains hold+movement, not a delayed outward arrival.
    An interception scheduler MUST split that stationary window from motion;
    ordinary scout execution must never be used to implement this mission.
    Runtime delays/encounters still need an actual-time return replan.
    """
    if (type(patrol_seconds) is not int or type(maximum_patrol_seconds) is not int
            or not 0 <= patrol_seconds <= maximum_patrol_seconds <= 86400):
        raise ValueError('interception_patrol_bounds')
    planned = plan_travel(seed, rules, military, stacks, start, target, started_us,
        modifiers=modifiers, rail_path=rail_path)
    outward = planned.durations_us[:planned.turn_index]
    wait = patrol_seconds*1_000_000
    definitions = [military.units[s.unit] for s in stacks]
    returning = segment_durations(seed, rules, planned.points[planned.turn_index:], planned.speed,
        min(d.frost_resistance for d in definitions) + planned.modifiers.frost_resistance,
        all(d.movement == 'air' for d in definitions), started_us+sum(outward)+wait,
        speed_permille=planned.modifiers.speed_permille, rail=planned.algorithm == 'rail-travel-1')
    return replace(planned, durations_us=(*outward, returning[0]+wait, *returning[1:]))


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
