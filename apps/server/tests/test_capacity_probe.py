"""Opt-in single-world capacity probe. Run against a disposable migrated TestDB."""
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
CONCURRENT = 20
ROUNDS = 75
NETWORK_ORIGIN = "http://web:8080"


def percentile(values: list[float], fraction: float) -> float:
    return sorted(values)[ceil(len(values) * fraction) - 1]


@pytest.mark.skipif(os.getenv("IRONWINTER_CAPACITY_PROBE") != "1", reason="opt-in capacity measurement")
def test_single_world_capacity() -> None:
    assert engine.url.database == "ironwinter_capacity"
    network = os.getenv("IRONWINTER_CAPACITY_NETWORK") == "1"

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

    with account(admin=True) as operator:
        response = admin_command(operator, "/worlds", {
            "name": "Capacity probe", "mode": "public", "speed": 1,
            "ruleset": "interception-1", "reason": "Isolated capacity measurement",
        })
        assert response.status_code == 201, response.text
    world_id = UUID(response.json()["world_id"])
    prefix = f"/api/v1/worlds/{world_id}"

    def join(index: int) -> None:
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
        citizens: list[Client] = []
        for index in range(MEMBERS - CONCURRENT, MEMBERS):
            citizen = stack.enter_context(account())
            response = command(citizen, f"/{world_id}/join", {
                "city_name": f"Capacity City {index}", "faction": "foundry",
            })
            assert response.status_code == 200, response.text
            citizens.append(citizen)
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Membership).where(
                Membership.world_id == world_id)) == MEMBERS
        print(f"Setup: {MEMBERS} memberships in {perf_counter() - started:.1f}s", flush=True)

        stopped = Event()
        worker_samples: list[float] = []
        lag_samples: list[int] = []
        lock_samples: list[int] = []

        def monitor() -> None:
            while not stopped.is_set():
                with sessions() as db:
                    lag_samples.append(event_lag(db, db.get_one(World, world_id)).lag_us)
                    lock_samples.append(db.execute(text("""
                        SELECT count(*) FROM pg_stat_activity
                        WHERE datname = current_database() AND wait_event_type = 'Lock'
                    """)).scalar_one())
                if not network:
                    tick = perf_counter()
                    process_world(world_id)
                    assert publish_outbox(world_id)
                    worker_samples.append((perf_counter() - tick) * 1000)
                stopped.wait(0.5)

        def traffic(citizen: Client) -> tuple[list[float], list[float]]:
            reads: list[float] = []
            ledger: list[float] = []
            response = command(citizen, f"/{world_id}/city/construction", {"plot": 2, "building": "coal_mine"})
            assert response.status_code == 200, response.text
            start = perf_counter()
            for round_number in range(ROUNDS):
                stopped.wait(max(0, start + round_number - perf_counter()))
                for suffix, timings in [("/city", reads), ("/city/ledger", ledger)]:
                    tick = perf_counter()
                    response = citizen.get(prefix + suffix)
                    timings.append((perf_counter() - tick) * 1000)
                    assert response.status_code == 200, response.text
            return reads, ledger

        started = perf_counter()
        print(f"Workload started at {datetime.now(UTC).isoformat()} for world {world_id}", flush=True)
        with ThreadPoolExecutor(max_workers=CONCURRENT + 1) as pool:
            background = pool.submit(monitor)
            try:
                samples = list(pool.map(traffic, citizens))
            finally:
                stopped.set()
            background.result()
        with sessions() as db:
            completed = db.scalar(select(func.count()).select_from(Job).where(
                Job.world_id == world_id, Job.status == "completed"))

        print(f"Workload: {CONCURRENT} clients, {perf_counter() - started:.1f}s, {completed} completed builds")
        print(f"Workload finished at {datetime.now(UTC).isoformat()}")
        for label, values in [
            ("city", [timing for reads, _ in samples for timing in reads]),
            ("ledger", [timing for _, ledger in samples for timing in ledger]),
            ("worker tick", worker_samples),
        ]:
            if values:
                print(f"{label}: n={len(values)}, p95={percentile(values, 0.95):.1f}ms, max={max(values):.1f}ms")
        print(f"Lag samples: n={len(lag_samples)}, max={max(lag_samples) / 1e6:.3f}s")
        print(f"DB lock samples: max={max(lock_samples)}, positive={sum(value > 0 for value in lock_samples)}")
        assert completed == CONCURRENT
