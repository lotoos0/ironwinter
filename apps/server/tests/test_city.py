from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import subprocess
import sys
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import Client
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.cities.models import Balance, Ledger, Plot
from app.cities.service import settle_jobs
from app.content import Catalog, load_catalog, scaled
from app.database import sessions
from app.main import app
from app.models import Account
from app.admin.models import AdminAudit
from app.security import origin
from app.simulation.clock import game_time
from app.simulation.models import Job, Outbox, ScheduledEvent
from app.worlds.models import World, WorldClock
from app.worlds.schemas import CommandResult
from app.worlds.service import clock_view, execute_command
from app.worker import process_world


def authenticate_player(client: Client, *, admin: bool = False) -> None:
    body = {"email": f"city-{uuid4().hex}@example.com", "password": "integration-city-password"}
    assert client.post("/api/v1/auth/register", json=body).status_code == 202
    if admin:
        with sessions.begin() as db:
            account = db.scalar(select(Account).where(Account.email == body["email"]))
            assert account
            account.is_admin = True
    response = client.post("/api/v1/auth/login", json=body)
    assert response.status_code == 200
    client.headers["x-csrf-token"] = response.json()["csrf"]


def player(*, admin: bool = False) -> TestClient:
    client = TestClient(app, base_url=origin, headers={"origin": origin})
    authenticate_player(client, admin=admin)
    return client


def test_authenticated_burst_releases_connections_after_missing_world() -> None:
    # Exceed both the connection pool and the sync thread limit. Authentication
    # holds a connection until the endpoint finishes, even for a private 404.
    burst = Barrier(48, timeout=10)
    with player() as client:
        def read(_: int) -> int:
            burst.wait()
            return client.get(f"/api/v1/worlds/{uuid4()}/city/ledger").status_code

        with ThreadPoolExecutor(max_workers=burst.parties) as pool:
            assert list(pool.map(read, range(burst.parties))) == [404] * burst.parties
        assert client.get("/api/v1/auth/session").status_code == 200


def command(client: Client, path: str, data: dict, key: UUID | None = None):
    return client.post("/api/v1/worlds" + path, json=data,
                       headers={"Idempotency-Key": str(key or uuid4())})


def admin_command(client: Client, path: str, data: dict, key: UUID | None = None):
    # M1 compatibility fixtures deliberately retain their immutable foundation
    # rules; M2 default-world tests use the HTTP endpoint without this override.
    if path == "/worlds":
        data = {"ruleset": "foundation-1", **data}
    return client.post("/api/v1/admin" + path, json=data,
                       headers={"Idempotency-Key": str(key or uuid4())})


def city_setup(client: TestClient) -> tuple[str, dict]:
    with player(admin=True) as operator:
        created = admin_command(operator, "/worlds", {"name": "Integration Winter", "speed": 1,
                                                      "reason": "Integration test server setup"})
    assert created.status_code == 201, created.text
    world = created.json()["world_id"]
    joined = command(client, f"/{world}/join", {"faction": "foundry", "city_name": "New Furnace"})
    assert joined.status_code == 200, joined.text
    overview = client.get(f"/api/v1/worlds/{world}/city")
    assert overview.status_code == 200, overview.text
    return world, overview.json()


def test_starter_city_idempotency_and_world_isolation() -> None:
    with player(admin=True) as client, player() as stranger:
        key = uuid4()
        body = {"name": "Receipt Winter", "speed": 5, "mode": "development",
                "reason": "Isolated administrator scenario"}
        first = admin_command(client, "/worlds", body, key)
        assert first.status_code == 201, first.text
        assert admin_command(client, "/worlds", body, key).json() == first.json()
        assert admin_command(client, "/worlds", {**body, "speed": 10}, key).status_code == 409
        world = first.json()["world_id"]
        assert all(w["id"] != world for w in stranger.get("/api/v1/worlds").json())
        assert stranger.get(f"/api/v1/worlds/{world}/city").status_code == 404
        assert command(stranger, f"/{world}/join", {"faction": "foundry", "city_name": "Intruder"}).status_code == 404
        join = {"faction": "iron_rail", "city_name": "Furnace Junction"}
        assert command(client, f"/{world}/join", {**join, "city_name": "  x  "}).status_code == 422
        join_key = uuid4()
        first_join = command(client, f"/{world}/join", join, join_key)
        assert first_join.status_code == 200, first_join.text
        assert command(client, f"/{world}/join", join, join_key).json() == first_join.json()
        assert command(client, f"/{world}/join", join).status_code == 409
        city = client.get(f"/api/v1/worlds/{world}/city").json()
        assert city["balances"]["steel"] == 3_000_000
        assert len(city["plots"]) == 12 and city["plots"][0]["building"] == "generator"
        vacant = [p for p in city["plots"] if p["unlocked"] and p["building"] is None]
        assert len(vacant) > 1 and vacant[0]["quotes"]
        assert all(p["quotes"] == vacant[0]["quotes"] for p in vacant)
        assert all(not p["quotes"] for p in city["plots"] if not p["unlocked"])
        assert all(q["building"] == "generator" for q in city["plots"][0]["quotes"])
        assert city["plots"][0]["level"] == 1 and city["population"] == 100
        assert len(client.get(f"/api/v1/worlds/{world}/city/ledger").json()) == 8
        assert command(client, f"/{world}/city/construction", {"plot": 11, "building": "coal_mine"}).status_code == 409
        assert command(client, f"/{world}/city/construction", {"plot": 2, "building": "generator"}).status_code == 409
        assert command(client, f"/{world}/city/construction", {"plot": 2, "building": "coal_mine", "cost": 0}).status_code == 422


def test_concurrent_spend_and_duplicate_receipt_conserve_balances() -> None:
    with player() as client:
        world, city = city_setup(client)
        world_id, city_id = UUID(world), UUID(city["id"])
        with sessions.begin() as db:
            balance = db.get(Balance, (world_id, city_id, "steel"))
            assert balance
            delta = 150_000 - balance.amount
            balance.amount += delta
            db.add(Ledger(world_id=world_id, city_id=city_id, resource="steel", delta=delta,
                          reason="test_fixture_sink", correlation_id=uuid4(), game_us=0))
        headers, cookies = dict(client.headers), dict(client.cookies)

        def spend(plot: int, key: UUID):
            with TestClient(app, base_url=origin, headers=headers, cookies=cookies) as concurrent:
                return command(concurrent, f"/{world}/city/construction",
                               {"plot": plot, "building": "coal_mine"}, key)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda p: spend(p, uuid4()), [2, 3]))
        assert sorted(r.status_code for r in responses) == [200, 409]
        assert next(r for r in responses if r.status_code == 409).json()["detail"] == "insufficient_resources"
        with sessions() as db:
            balance = db.get(Balance, (world_id, city_id, "steel"))
            assert balance and balance.amount == 0
            assert db.scalar(select(func.sum(Ledger.delta)).where(
                Ledger.world_id == world_id, Ledger.city_id == city_id, Ledger.resource == "steel")) == 0

    with player() as client:
        world, city = city_setup(client)
        headers, cookies = dict(client.headers), dict(client.cookies)
        same_key = uuid4()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: spend(2, same_key), [0, 1]))
        assert [r.status_code for r in responses] == [200, 200]
        assert responses[0].json() == responses[1].json()
        current = client.get(f"/api/v1/worlds/{world}/city").json()
        assert current["balances"]["steel"] == 2_850_000 and len(current["jobs"]) == 1


def test_construction_timing_is_opt_in_and_excludes_replays(monkeypatch) -> None:
    with player() as client:
        body = {"plot": 2, "building": "coal_mine"}
        monkeypatch.delenv("IRONWINTER_CONSTRUCTION_TIMING", raising=False)
        world, _ = city_setup(client)
        normal = command(client, f"/{world}/city/construction", body)
        assert normal.status_code == 200 and "Server-Timing" not in normal.headers
        monkeypatch.setenv("IRONWINTER_CONSTRUCTION_TIMING", "1")
        world, _ = city_setup(client)
        path, key = f"/{world}/city/construction", uuid4()
        first = command(client, path, body, key)
        assert first.status_code == 200
        phases = dict(part.strip().split(";dur=") for part in first.headers["Server-Timing"].split(","))
        assert phases.keys() == {"world", "build", "receipt"}
        assert all(float(value) >= 0 for value in phases.values())
        replay = command(client, path, body, key)
        assert replay.json() == first.json() and "Server-Timing" not in replay.headers


def test_cancel_refund_revision_and_job_authorization() -> None:
    with player() as client, player() as stranger:
        world, city = city_setup(client)
        result = command(client, f"/{world}/city/construction",
                         {"plot": 2, "building": "coal_mine", "expected_revision": city["clock"]["revision"]})
        assert result.status_code == 200, result.text
        job = result.json()["result"]["job_id"]
        assert command(client, f"/{world}/city/construction", {
            "plot": 3, "building": "coal_mine", "expected_revision": city["clock"]["revision"]}).status_code == 409
        assert command(stranger, f"/{world}/join", {"faction": "black_oil", "city_name": "Other Furnace"}).status_code == 200
        assert command(stranger, f"/{world}/jobs/{job}/cancel", {}).status_code == 404
        stranger_city = stranger.get(f"/api/v1/worlds/{world}/city").json()
        assert stranger_city["id"] != city["id"] and stranger_city["jobs"] == []
        key = uuid4()
        cancelled = command(client, f"/{world}/jobs/{job}/cancel", {}, key)
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["result"]["refund"]["steel"] == 112_500
        assert command(client, f"/{world}/jobs/{job}/cancel", {}, key).json() == cancelled.json()
        assert command(client, f"/{world}/jobs/{job}/cancel", {}).status_code == 409
        current = client.get(f"/api/v1/worlds/{world}/city").json()
        assert current["plots"][2]["building"] is None
        assert current["balances"]["steel"] == 2_962_500


def test_worker_crash_rollback_fresh_process_and_retry() -> None:
    with player() as client:
        world, city = city_setup(client)
        result = command(client, f"/{world}/city/construction", {"plot": 2, "building": "coal_mine"})
        assert result.status_code == 200, result.text
        world_id, job_id, city_id = UUID(world), UUID(result.json()["result"]["job_id"]), UUID(city["id"])
        with sessions.begin() as db:
            clock = db.get(WorldClock, world_id)
            assert clock
            clock.wall_anchor -= timedelta(minutes=10)
        with sessions() as db:
            locked = db.scalar(select(World).where(World.id == world_id).with_for_update())
            assert locked
            assert not settle_jobs(db, locked, datetime.now(UTC))
            assert db.get(Job, job_id).status == "completed"
            # Crash before commit: PostgreSQL must roll back all consequences.
            db.rollback()
        with sessions() as db:
            assert db.get(Job, job_id).status == "active"
            assert db.get(Plot, (world_id, city_id, 2)).level == 0
        code = "from uuid import UUID; from app.worker import process_world; process_world(UUID('" + world + "'))"
        for _ in range(2):
            subprocess.run([sys.executable, "-c", code], check=True, timeout=30)
        with sessions() as db:
            assert db.get(Job, job_id).status == "completed"
            assert db.get(Plot, (world_id, city_id, 2)).level == 1
            assert db.scalar(select(func.count()).select_from(ScheduledEvent).where(
                ScheduledEvent.job_id == job_id, ScheduledEvent.done.is_(True))) == 1
            assert db.scalar(select(func.count()).select_from(Outbox).where(
                Outbox.world_id == world_id, Outbox.kind == "construction_completed")) == 1
        current = client.get(f"/api/v1/worlds/{world}/city").json()
        assert current["balances"]["steel"] == 2_850_000


def test_cross_world_foreign_key_constraint() -> None:
    with player() as client:
        world, city = city_setup(client)
        other, _ = city_setup(client)
        with sessions() as db, pytest.raises(IntegrityError):
            db.add(Balance(world_id=UUID(other), city_id=UUID(city["id"]), resource="coal", amount=1))
            db.commit()


def test_worker_outbox_does_not_deadlock_with_account_command_lock() -> None:
    with player() as client:
        world, city = city_setup(client)
        result = command(client, f"/{world}/city/construction", {"plot": 2, "building": "coal_mine"})
        assert result.status_code == 200
        world_id = UUID(world)
        with sessions.begin() as db:
            clock = db.get(WorldClock, world_id)
            assert clock
            clock.wall_anchor -= timedelta(minutes=10)
            account_id = db.scalar(select(Account.id).where(Account.email == client.get("/api/v1/auth/session").json()["email"]))
            assert account_id
        # A command has locked its account but not yet its world. An independent
        # worker must still be able to commit outbox rows referencing that account.
        with ThreadPoolExecutor(max_workers=1) as pool, sessions() as db:
            def concurrent_completion() -> CommandResult:
                pool.submit(process_world, world_id).result(timeout=10)
                clock = db.get(WorldClock, world_id)
                assert clock
                return CommandResult(world_id=world_id, clock=clock_view(clock, datetime.now(UTC)), result={})
            execute_command(db, account_id, uuid4(), ["test_worker_fk_lock_order"], concurrent_completion)
        current = client.get(f"/api/v1/worlds/{world}/city").json()
        assert current["plots"][2]["level"] == 1


def test_clock_integer_boundaries_and_catalog_validation() -> None:
    anchor = datetime(2026, 1, 1, tzinfo=UTC)
    clock = WorldClock(world_id=uuid4(), game_us=19, wall_anchor=anchor, speed=5, paused=False, revision=0)
    assert game_time(clock, anchor + timedelta(microseconds=7)) == 54
    assert game_time(clock, anchor - timedelta(seconds=1)) == 19
    clock.paused = True
    assert game_time(clock, anchor + timedelta(days=1000)) == 19
    for level in range(1, 21):
        expected = int((Decimal(150_000) * Decimal("1.55") ** (level - 1)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        assert scaled(150_000, level, 155) == expected
    invalid = load_catalog().model_dump()
    invalid["buildings"]["command_center"]["requires"] = {"coal_mine": 1}
    with pytest.raises(ValidationError, match="Cyclic"):
        Catalog.model_validate(invalid)


def test_multiplayer_first_admin_authorization_audit_and_development_isolation() -> None:
    with player() as ordinary, player(admin=True) as operator:
        body = {"name": "Development Scenario", "mode": "development", "speed": 10,
                "reason": "Deterministic development acceptance scenario"}
        assert command(ordinary, "", body).status_code == 405
        assert admin_command(ordinary, "/worlds", body).status_code == 403
        created = admin_command(operator, "/worlds", body)
        assert created.status_code == 201, created.text
        world = created.json()["world_id"]
        assert command(operator, f"/{world}/join", {"faction": "foundry", "city_name": "Scenario Furnace"}).status_code == 200
        city = operator.get(f"/api/v1/worlds/{world}/city").json()
        assert ordinary.get(f"/api/v1/worlds/{world}/city").status_code == 404
        assert admin_command(ordinary, f"/worlds/{world}/advance", {"seconds": 600, "reason": "Unauthorized time manipulation"}).status_code == 403
        assert admin_command(ordinary, f"/worlds/{world}/resources", {
            "city_id": city["id"], "amounts": {"steel": 1000}, "reason": "Unauthorized resource generation"}).status_code == 403
        assert ordinary.post(f"/api/v1/worlds/{world}/pause", json={}).status_code == 404
        assert ordinary.post(f"/api/v1/worlds/{world}/speed", json={"speed": 10}).status_code == 404
        build = command(operator, f"/{world}/city/construction", {"plot": 2, "building": "coal_mine"})
        assert build.status_code == 200, build.text
        grant_key = uuid4()
        grant_body = {"city_id": city["id"], "amounts": {"steel": 10_000}, "reason": "Reproducible resource generation scenario"}
        grant = admin_command(operator, f"/worlds/{world}/resources", grant_body, grant_key)
        assert grant.status_code == 200, grant.text
        assert admin_command(operator, f"/worlds/{world}/resources", grant_body, grant_key).json() == grant.json()
        advance_key = uuid4()
        advance_body = {"seconds": 600, "reason": "Complete the scheduled test construction"}
        advanced = admin_command(operator, f"/worlds/{world}/advance", advance_body, advance_key)
        assert advanced.status_code == 200, advanced.text
        assert admin_command(operator, f"/worlds/{world}/advance", advance_body, advance_key).json() == advanced.json()
        after = operator.get(f"/api/v1/worlds/{world}/city").json()
        assert after["plots"][2]["level"] == 1 and after["clock"]["speed"] == 10
        assert after["balances"]["steel"] == 2_860_000
        public, public_city = city_setup(ordinary)
        assert admin_command(operator, f"/worlds/{public}/advance", advance_body).status_code == 403
        assert admin_command(operator, f"/worlds/{public}/resources", {
            **grant_body, "city_id": public_city["id"]}).status_code == 403
        assert admin_command(operator, f"/worlds/{world}/resources", {
            **grant_body, "city_id": public_city["id"]}).status_code == 404
        assert ordinary.get("/api/v1/admin/audit").status_code == 403
        assert operator.get("/api/v1/admin/audit").status_code == 200
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(AdminAudit).where(
                AdminAudit.world_id == UUID(world), AdminAudit.action == "development_resources_generated")) == 1
            assert db.scalar(select(func.count()).select_from(AdminAudit).where(
                AdminAudit.world_id == UUID(world), AdminAudit.action == "development_time_advanced")) == 1


def test_active_jobs_remain_visible_after_many_newer_cancelled_orders() -> None:
    with player() as client:
        world, _ = city_setup(client)
        first = command(client, f"/{world}/city/construction", {"plot": 2, "building": "coal_mine"})
        assert first.status_code == 200
        first_id = first.json()["result"]["job_id"]
        for _ in range(51):
            job = command(client, f"/{world}/city/construction", {"plot": 3, "building": "coal_mine"})
            assert job.status_code == 200, job.text
            cancelled = command(client, f"/{world}/jobs/{job.json()['result']['job_id']}/cancel", {})
            assert cancelled.status_code == 200, cancelled.text
        current = client.get(f"/api/v1/worlds/{world}/city").json()
        assert len(current["jobs"]) == 50
        assert current["jobs"][0]["id"] == first_id
        assert current["construction_workers"] == 5


def test_refund_is_limited_by_storage_after_development_grant() -> None:
    with player(admin=True) as operator:
        result = admin_command(operator, "/worlds", {"name": "Storage Scenario", "mode": "development",
                                                   "reason": "Storage refund boundary regression"})
        assert result.status_code == 201
        world = result.json()["world_id"]
        assert command(operator, f"/{world}/join", {"faction": "foundry", "city_name": "Storage Furnace"}).status_code == 200
        city = operator.get(f"/api/v1/worlds/{world}/city").json()
        job = command(operator, f"/{world}/city/construction", {"plot": 2, "building": "coal_mine"})
        assert job.status_code == 200
        granted = admin_command(operator, f"/worlds/{world}/resources", {
            "city_id": city["id"], "amounts": {"steel": city["capacity"] - 2_850_000},
            "reason": "Fill storage while construction remains active"})
        assert granted.status_code == 200, granted.text
        cancelled = command(operator, f"/{world}/jobs/{job.json()['result']['job_id']}/cancel", {})
        assert cancelled.status_code == 200
        assert cancelled.json()["result"]["refund"]["steel"] == 0
        current = operator.get(f"/api/v1/worlds/{world}/city").json()
        assert current["balances"]["steel"] == city["capacity"]
        ledger_total = sum(e["delta"] for e in operator.get(f"/api/v1/worlds/{world}/city/ledger").json() if e["resource"] == "steel")
        assert ledger_total == city["capacity"]
