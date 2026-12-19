"""Opt-in capacity probe. Run against a disposable migrated TestDB."""
import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from math import ceil
from threading import Event
from time import perf_counter
from uuid import UUID

import pytest
from httpx import Client
from sqlalchemy import func, select, text

from app.database import engine, sessions
from app.simulation.models import Job
from app.worker import process_world, publish_outbox
from app.worker_health import event_lag
from app.worlds.models import Membership, World
from tests.test_city import admin_command, authenticate_player, command, player

MEMBERS = 500
CONCURRENT = int(os.getenv("IRONWINTER_CAPACITY_CLIENTS", "20"))
ROUNDS = 75
NETWORK_ORIGIN = "http://web:8080"


def percentile(values: list[float], fraction: float) -> float:
    return sorted(values)[ceil(len(values) * fraction) - 1]


@pytest.mark.skipif(os.getenv("IRONWINTER_CAPACITY_PROBE") != "1", reason="opt-in capacity measurement")
def test_capacity() -> None:
    assert engine.url.database == "ironwinter_capacity"
    network = os.getenv("IRONWINTER_CAPACITY_NETWORK") == "1"
    world_count = int(os.getenv("IRONWINTER_CAPACITY_WORLDS", "1"))
    assert CONCURRENT in (20, 50, 100)
    assert world_count in (1, 2, 4, 5, 10, 20) and CONCURRENT % world_count == 0
    mixed = os.getenv("IRONWINTER_CAPACITY_MIXED") == "1"
    market = os.getenv("IRONWINTER_CAPACITY_MARKET") == "1"

    @contextmanager
    def account(*, admin: bool = False) -> Iterator[Client]:
        if network:
            with Client(base_url=NETWORK_ORIGIN, headers={"origin": NETWORK_ORIGIN},
                        timeout=15, trust_env=False) as citizen:
                authenticate_player(citizen, admin=admin)
                yield citizen
        else:
            with player(admin=admin) as citizen:
                yield citizen

    world_ids = []
    with account(admin=True) as operator:
        for index in range(world_count):
            response = admin_command(operator, "/worlds", {
                "name": f"Capacity probe {index + 1}", "mode": "public", "speed": 1,
                "ruleset": "interception-1", "reason": "Isolated capacity measurement",
            })
            assert response.status_code == 201, response.text
            world_ids.append(UUID(response.json()["world_id"]))

    def join(index: int) -> None:
        world_id = world_ids[index % world_count]
        with account() as citizen:
            response = command(citizen, f"/{world_id}/join", {
                "city_name": f"Capacity City {index}", "faction": "foundry",
            })
            assert response.status_code == 200, response.text

    started = perf_counter()
    # Password hashing during setup is outside the measured workload.
    with ThreadPoolExecutor(max_workers=4) as setup:
        list(setup.map(join, range(MEMBERS - CONCURRENT)))
    with ExitStack() as stack:
        citizens: list[tuple[Client, UUID]] = []
        for index in range(MEMBERS - CONCURRENT, MEMBERS):
            world_id = world_ids[index % world_count]
            citizen = stack.enter_context(account())
            response = command(citizen, f"/{world_id}/join", {
                "city_name": f"Capacity City {index}", "faction": "foundry",
            })
            assert response.status_code == 200, response.text
            citizens.append((citizen, world_id))
        with sessions() as db:
            for world_id in world_ids:
                assert db.scalar(select(func.count()).select_from(Membership).where(
                    Membership.world_id == world_id)) == MEMBERS // world_count
        print(f"Setup: {MEMBERS} memberships across {world_count} worlds in {perf_counter() - started:.1f}s", flush=True)

        stopped = Event()
        worker_samples: list[float] = []
        lag_samples: dict[UUID, list[int]] = {world_id: [] for world_id in world_ids}
        lock_samples: list[int] = []

        def monitor() -> None:
            while not stopped.is_set():
                with sessions() as db:
                    for world_id in world_ids:
                        lag_samples[world_id].append(event_lag(db, db.get_one(World, world_id)).lag_us)
                    lock_samples.append(db.execute(text("""
                        SELECT count(*) FROM pg_stat_activity
                        WHERE datname = current_database() AND wait_event_type = 'Lock'
                    """)).scalar_one())
                if not network:
                    tick = perf_counter()
                    for world_id in world_ids:
                        process_world(world_id)
                        assert publish_outbox(world_id)
                    worker_samples.append((perf_counter() - tick) * 1000)
                stopped.wait(0.5)

        def traffic(participant: tuple[Client, UUID]) -> dict[str, list[float]]:
            citizen, world_id = participant
            prefix = f"/api/v1/worlds/{world_id}"
            paths = ["/city", "/city/ledger"]
            if mixed:
                paths.append("/map")
            if market:
                paths.append("/market")
            timings: dict[str, list[float]] = {path: [] for path in paths}
            timings["round start delay"] = []
            tick = perf_counter()
            response = command(citizen, f"/{world_id}/city/construction", {"plot": 2, "building": "coal_mine"})
            timings["POST construction"] = [(perf_counter() - tick) * 1000]
            assert response.status_code == 200, response.text
            if network:
                phases = dict(part.strip().split(";dur=") for part in response.headers["Server-Timing"].split(","))
                assert phases.keys() == {"world", "build", "receipt"}
                for phase, value in phases.items():
                    timings[f"construction {phase}"] = [float(value)]
                measured = sum(map(float, phases.values()))
                timings["construction outside phases"] = [timings["POST construction"][0] - measured]
            start = perf_counter()
            for round_number in range(ROUNDS):
                scheduled = start + round_number
                stopped.wait(max(0, scheduled - perf_counter()))
                timings["round start delay"].append(max(0, perf_counter() - scheduled) * 1000)
                for suffix in paths:
                    if suffix == "/map" and round_number % 5:
                        continue
                    if suffix == "/market" and round_number % 10 != 3:
                        continue
                    tick = perf_counter()
                    response = citizen.get(prefix + suffix)
                    timings[suffix].append((perf_counter() - tick) * 1000)
                    assert response.status_code == 200, response.text
            return timings

        started = perf_counter()
        print(f"Workload started at {datetime.now(UTC).isoformat()} for worlds {world_ids}", flush=True)
        with ThreadPoolExecutor(max_workers=CONCURRENT + 1) as pool:
            background = pool.submit(monitor)
            try:
                samples = list(pool.map(traffic, citizens))
            finally:
                stopped.set()
            background.result()
        with sessions() as db:
            completed = dict(db.execute(select(Job.world_id, func.count()).where(
                Job.world_id.in_(world_ids), Job.status == "completed").group_by(Job.world_id)).all())

        print(f"Workload: {CONCURRENT} clients, {perf_counter() - started:.1f}s, {sum(completed.values())} completed builds")
        print(f"Workload finished at {datetime.now(UTC).isoformat()}")
        measurements = {path: [duration for sample in samples for duration in sample[path]]
                        for path in samples[0]}
        if worker_samples:
            measurements["worker tick"] = worker_samples
        for label, values in measurements.items():
            print(f"{label}: n={len(values)}, p95={percentile(values, 0.95):.1f}ms, "
                  f"p99={percentile(values, 0.99):.1f}ms, max={max(values):.1f}ms")
        for world_id, delays in lag_samples.items():
            print(f"World {world_id}: completed={completed.get(world_id, 0)}, "
                  f"lag samples={len(delays)}, max lag={max(delays) / 1e6:.3f}s")
        print(f"DB lock samples: max={max(lock_samples)}, positive={sum(value > 0 for value in lock_samples)}")
        assert completed == dict.fromkeys(world_ids, CONCURRENT // world_count)
