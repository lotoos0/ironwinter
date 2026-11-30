"""Deterministic rail connectivity over caller-authorized, usable physical edges."""
from collections import deque
from dataclasses import dataclass
from collections.abc import Iterable

from app.exploration.geography import Point


def valid_point(point: Point) -> bool:
    return (isinstance(point, tuple) and len(point) == 2
            and all(type(value) is int and 0 <= value < 256 for value in point))


@dataclass(frozen=True)
class RailEdge:
    a: Point
    b: Point
    condition: int

    def __post_init__(self) -> None:
        if (not valid_point(self.a) or not valid_point(self.b)
                or abs(self.a[0] - self.b[0]) + abs(self.a[1] - self.b[1]) != 1
                or type(self.condition) is not int or not 0 <= self.condition <= 1000):
            raise ValueError('Invalid physical rail edge')

    @property
    def key(self) -> tuple[Point, Point]:
        return min(self.a, self.b), max(self.a, self.b)


def connected_route(start: Point, target: Point, edges: Iterable[RailEdge], *,
                    minimum_condition: int) -> tuple[Point, ...]:
    """Shortest tile path; stable coordinate tie-break independent of SQL row order.

    Ownership/treaty filtering and commissioning belong to the caller's world
    transaction. A missing/damaged/forbidden edge is never filled by map routing.
    """
    if (not valid_point(start) or not valid_point(target) or start == target
            or type(minimum_condition) is not int or not 1 <= minimum_condition <= 1000):
        raise ValueError('Invalid rail route request')
    graph: dict[Point, set[Point]] = {}
    seen: set[tuple[Point, Point]] = set()
    for edge in edges:
        if edge.key in seen:
            raise ValueError('Duplicate physical rail edge')
        seen.add(edge.key)
        if edge.condition >= minimum_condition:
            graph.setdefault(edge.a, set()).add(edge.b)
            graph.setdefault(edge.b, set()).add(edge.a)
    parents: dict[Point, Point | None] = {start: None}
    frontier = deque([start])
    while frontier:
        point = frontier.popleft()
        for adjacent in sorted(graph.get(point, ())):
            if adjacent in parents:
                continue
            parents[adjacent] = point
            if adjacent == target:
                result = [target]
                cursor = point
                while True:
                    result.append(cursor)
                    parent = parents[cursor]
                    if parent is None:
                        break
                    cursor = parent
                return tuple(reversed(result))
            frontier.append(adjacent)
    raise ValueError('rail_requires_tracks')


def validate_path(points: tuple[Point, ...], start: Point, target: Point) -> None:
    """Defend the transport kernel against non-adjacent or cyclic route input."""
    if (not isinstance(points, tuple) or not 2 <= len(points) <= 256 * 256
            or points[0] != start or points[-1] != target
            or any(not valid_point(point) for point in points)
            or len(set(points)) != len(points)
            or any(abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1
                   for a, b in zip(points, points[1:]))):
        raise ValueError('Invalid connected rail path')
