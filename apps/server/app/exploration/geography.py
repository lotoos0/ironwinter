"""map-1 pure seeded geography, fair spawn slots and deterministic land routing."""
import hashlib
import heapq
from dataclasses import dataclass
from functools import lru_cache

from app.exploration.rules import ExplorationRules, TERRAINS

Point = tuple[int, int]


def sample(seed: int, *parts: object) -> int:
    value = ":".join(str(p) for p in ("map-1", seed, *parts))
    return int.from_bytes(hashlib.sha256(value.encode("ascii")).digest()[:8], "big")


def region(point: Point) -> int:
    return point[1] // 32 * 8 + point[0] // 32


@lru_cache(maxsize=32)
def spawn_slots(seed: int) -> tuple[Point, ...]:
    # 625 slots, ten tiles apart; ordering changes with the seed, not faction.
    return tuple(sorted(((x, y) for y in range(8, 249, 10) for x in range(8, 249, 10)),
                        key=lambda p: (sample(seed, "spawn", *p), p)))


def circle(center: Point, radius: int, size: int = 256) -> set[Point]:
    return {(x, y) for y in range(max(0, center[1] - radius), min(size, center[1] + radius + 1))
            for x in range(max(0, center[0] - radius), min(size, center[0] + radius + 1))
            if (x - center[0]) ** 2 + (y - center[1]) ** 2 <= radius ** 2}


@dataclass(frozen=True)
class Tile:
    terrain: str
    resource: str | None = None


def tile(seed: int, point: Point) -> Tile:
    x, y = point
    if not (0 <= x < 256 and 0 <= y < 256):
        raise ValueError("Map coordinate outside world")
    # Every potential settlement has the same accessible starter opportunity;
    # no need to move terrain/resources when a player joins.
    home = (min(248, max(8, 8 + ((x - 3) // 10) * 10)),
            min(248, max(8, 8 + ((y - 3) // 10) * 10)))
    dx, dy = x - home[0], y - home[1]
    resources = {(3, 0): "coal", (-3, 0): "ore", (0, 3): "food"}
    if (dx, dy) in resources:
        return Tile("frozen_plains", resources[dx, dy])
    if dx * dx + dy * dy <= 4:
        return Tile("frozen_plains")
    biome = sample(seed, "biome", x // 8, y // 8) % len(TERRAINS)
    terrain = TERRAINS[biome]
    deposits = {"iron_mountains": "ore", "black_forest": "coal", "thermal_valleys": "food", "frozen_lakes": "oil"}
    resource = deposits.get(terrain) if sample(seed, "deposit", x, y) % 17 == 0 else None
    return Tile(terrain, resource)


def route(seed: int, rules: ExplorationRules, start: Point, target: Point, *, air: bool = False) -> tuple[Point, ...]:
    """A* over four adjacent tiles; stable ties. Rail requires actual tracks later."""
    if any(not 0 <= coordinate < rules.size for p in (start, target) for coordinate in p):
        raise ValueError("Map coordinate outside world")
    frontier = [(0, 0, start)]
    costs = {start: 0}
    parents: dict[Point, Point] = {}
    minimum = 1000 if air else min(rules.travel_permille.values())
    while frontier:
        _, cost, point = heapq.heappop(frontier)
        if cost != costs[point]:
            continue
        if point == target:
            path = [point]
            while point != start:
                point = parents[point]
                path.append(point)
            return tuple(reversed(path))
        x, y = point
        for adjacent in ((x - 1, y), (x, y - 1), (x, y + 1), (x + 1, y)):
            if not all(0 <= c < rules.size for c in adjacent):
                continue
            distance = cost + (1000 if air else rules.travel_permille[tile(seed, adjacent).terrain])
            if distance < costs.get(adjacent, 2**63):
                costs[adjacent], parents[adjacent] = distance, point
                heuristic = (abs(target[0] - adjacent[0]) + abs(target[1] - adjacent[1])) * minimum
                heapq.heappush(frontier, (distance + heuristic, distance, adjacent))
    raise RuntimeError("Connected frozen world has no route")
