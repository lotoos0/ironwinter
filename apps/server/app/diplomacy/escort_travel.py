"""Server-side approach and fallback return for a predicted convoy stop."""
from collections.abc import Iterable
from dataclasses import dataclass

from app.combat.engine import Stack
from app.combat.rules import MilitaryCatalog
from app.exploration.geography import Point
from app.exploration.rules import ExplorationRules
from app.exploration.travel import (
    TravelModifiers, TravelPlan, initial_supplies, plan_rendezvous, plan_travel, segment_durations,
)


def plan_approach(seed: int, rules: ExplorationRules, military: MilitaryCatalog,
                  stacks: tuple[Stack, ...], home: Point, meeting: Point,
                  started_us: int, occupied_us: int, departure_us: int, *,
                  maximum_wait_us: int, modifiers: TravelModifiers | None = None,
                  rail_path: tuple[Point, ...] | None = None) -> TravelPlan:
    """Use only the provider's movement rights. Recheck occupancy on arrival."""
    if (any(type(t) is not int or t < 0 for t in
            (started_us, occupied_us, departure_us, maximum_wait_us))
            or occupied_us >= departure_us):
        raise ValueError('invalid_convoy_window')
    plan = plan_travel(seed, rules, military, stacks, home, meeting, started_us,
                       modifiers=modifiers, rail_path=rail_path)
    arrival = started_us + sum(plan.durations_us[:plan.turn_index])
    if arrival >= departure_us:
        raise ValueError('rendezvous_unreachable')
    if arrival < occupied_us:
        plan = plan_rendezvous(seed, rules, military, stacks, home, meeting,
                               started_us, occupied_us, maximum_wait_us=maximum_wait_us,
                               modifiers=modifiers, rail_path=rail_path)
    initial_supplies(plan)
    return plan


@dataclass(frozen=True, kw_only=True)
class EscortPlan(TravelPlan):
    follow_end: int

    def __post_init__(self) -> None:
        if (type(self.follow_end) is not int or not 0 < self.turn_index <= self.follow_end < len(self.points)
                or len(self.points) != len(self.durations_us) + 1
                or any(d <= 0 for d in self.durations_us)
                or any(not 0 <= v < 256 for p in self.points for v in p)
                or any(abs(a[0]-b[0])+abs(a[1]-b[1]) != 1 for a,b in zip(self.points, self.points[1:]))
                or self.points[0] in self.points[1:-1]
                or self.points[self.follow_end:] != retrace(self.points[:self.follow_end+1])):
            raise ValueError('invalid_escort_route')


def follow(seed: int, rules: ExplorationRules, military: MilitaryCatalog,
           stacks: tuple[Stack, ...], approach: TravelPlan, started_us: int,
           stops: Iterable[tuple[Point, int, int]], *,
           rail_edges: set[tuple[Point, Point]] | None = None) -> EscortPlan:
    """Keep the original meeting index. Only extend through reachable consecutive stops."""
    points = approach.points[:approach.turn_index + 1]
    elapsed = approach.durations_us[:approach.turn_index]
    now = started_us + sum(elapsed)
    units = [military.units[s.unit] for s in stacks]
    rail = approach.algorithm == 'rail-travel-1'
    frost = min(u.frost_resistance for u in units) + approach.modifiers.frost_resistance
    air = all(u.movement == 'air' for u in units)

    def timing(path: tuple[Point, ...], at: int) -> tuple[int, ...]:
        return segment_durations(seed, rules, path, approach.speed, frost, air, at,
                                 speed_permille=approach.modifiers.speed_permille, rail=rail)

    for point, occupied, departure in stops:
        last = points[-1]
        if abs(last[0] - point[0]) + abs(last[1] - point[1]) != 1 or occupied >= departure:
            raise ValueError('invalid_convoy_step')
        if rail and (not rail_edges or (min(last, point), max(last, point)) not in rail_edges):
            break
        arrival = max(occupied, now + timing((last, point), now)[0])
        if arrival >= departure:
            break
        elapsed = (*elapsed, arrival - now)
        points = (*points, point)
        now = arrival
        if point == points[0]:
            break
    reverse = retrace(points)
    data = vars(approach).copy()
    data.update(points=(*points, *reverse[1:]), durations_us=(*elapsed, *timing(reverse, now)))
    result = EscortPlan(**data, follow_end=len(points)-1)
    initial_supplies(result)
    return result


def retrace(points: tuple[Point, ...]) -> tuple[Point, ...]:
    # Retrace only the remaining path after cancelling backtracking and loops.
    path: list[Point] = []
    indices: dict[Point, int] = {}
    for tile in points:
        if tile in indices:
            while path[-1] != tile:
                del indices[path.pop()]
        else:
            indices[tile] = len(path)
            path.append(tile)
    return tuple(reversed(path))
