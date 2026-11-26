import itertools
import json
import subprocess
import sys

import pytest

from app.content import Catalog, catalog_id, load_catalog
from app.exploration.geography import circle, region, route, spawn_slots, tile
from app.exploration.rules import TERRAINS


def test_geography_has_fair_separated_seeded_slots_and_starter_resources() -> None:
    for seed in (0, 91, 2**63 - 1):
        slots = spawn_slots(seed)
        assert len(slots) == len(set(slots)) == 625
        assert len({region(p) for p in slots}) == 64
        assert all(abs(a[0] - b[0]) >= 10 or abs(a[1] - b[1]) >= 10 for a, b in itertools.combinations(slots, 2))
        for x, y in slots:
            assert tile(seed, (x, y)).terrain == "frozen_plains"
            assert [tile(seed, p).resource for p in ((x+3, y), (x-3, y), (x, y+3))] == ["coal", "ore", "food"]
    assert spawn_slots(0) != spawn_slots(91)
    assert {tile(91, (x, y)).terrain for x in range(256) for y in range(256)} == set(TERRAINS)


def test_geography_is_stable_across_processes_and_world_versions_are_immutable() -> None:
    code = "import json; from dataclasses import asdict; from app.exploration.geography import tile,spawn_slots; print(json.dumps([asdict(tile(91,(123,45))),spawn_slots(91)[:3]]))"
    expected = subprocess.run([sys.executable, "-c", code], check=True, text=True, capture_output=True).stdout
    assert subprocess.run([sys.executable, "-c", code], check=True, text=True, capture_output=True).stdout == expected
    assert json.loads(expected)[1] == [list(p) for p in spawn_slots(91)[:3]]
    for version in ("foundation-1", "survival-1", "military-1"):
        old = load_catalog(version)
        assert old.exploration is None and "exploration" not in old.model_dump(exclude_unset=True)
        assert catalog_id(Catalog.model_validate(old.model_dump(exclude_unset=True))) == catalog_id(old)


def test_paths_are_contiguous_deterministic_and_air_uses_shortest_distance() -> None:
    rules = load_catalog("exploration-1").exploration
    assert rules is not None
    start, target = (8, 8), (27, 22)
    for air in (False, True):
        path = route(92, rules, start, target, air=air)
        assert path[0] == start and path[-1] == target
        assert all(abs(a[0]-b[0])+abs(a[1]-b[1]) == 1 for a, b in zip(path, path[1:]))
        assert route(92, rules, start, target, air=air) == path
        if air:
            assert len(path)-1 == abs(start[0]-target[0])+abs(start[1]-target[1])
    assert route(0, rules, start, start) == (start,)
    assert circle((0, 0), 2) == {(0,0), (1,0), (2,0), (0,1), (1,1), (0,2)}
    with pytest.raises(ValueError):
        route(0, rules, (-1, 0), target)
    with pytest.raises(ValueError):
        tile(0, (256, 0))
