import copy
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.cities.models import Balance, City, Ledger, Plot
from app.database import sessions
from app.economy.kernel import replan_city, settle_timeline
from app.economy.persistence import load_state
from app.economy.models import EconomyCheckpoint
from app.military.models import Army, UnitLedger, UnitStack
from app.simulation.clock import game_time
from app.simulation.models import Job, Outbox
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import admin_command, command, player


def setup(operator, *, ruleset="military-1", speed=10):
    created = admin_command(operator, "/worlds", {"name": "Recruitment Integration", "mode": "development",
                                                 "ruleset": ruleset, "speed": speed,
                                                 "reason": "Real recruitment persistence regression"})
    assert created.status_code == 201, created.text
    world_id = UUID(created.json()["world_id"])
    joined = command(operator, f"/{world_id}/join", {"city_name": "Recruitment Hearth", "faction": "foundry"})
    assert joined.status_code == 200, joined.text
    city_id = UUID(joined.json()["result"]["city_id"])
    built = command(operator, f"/{world_id}/city/construction", {"plot": 2, "building": "barracks"})
    assert built.status_code == 200, built.text
    advanced = admin_command(operator, f"/worlds/{world_id}/advance", {"seconds": 600, "reason": "Finish barracks scenario setup"})
    assert advanced.status_code == 200, advanced.text
    with sessions.begin() as db:
        world = db.scalar(select(World).where(World.id == world_id).with_for_update())
        clock = db.get(WorldClock, world_id)
        now = datetime.now(UTC)
        # Internal deterministic fixture only; no player pause/speed route.
        clock.game_us, clock.wall_anchor, clock.paused = game_time(clock, now), now, True
        settle_timeline(db, world, db.get(City, city_id), world_catalog(db, world), clock.game_us)
    return world_id, city_id


def recruit(operator, world_id, *, count=3, key=None):
    return command(operator, f"/{world_id}/military/recruit", {"plot": 2, "unit": "frost_riflemen", "count": count}, key)


def test_recruitment_reserves_manpower_once_and_completion_moves_it_to_garrison() -> None:
    with player(admin=True) as operator:
        world_id, city_id = setup(operator)
        key = uuid4()
        first = recruit(operator, world_id, key=key)
        assert first.status_code == 200, first.text
        assert recruit(operator, world_id, key=key).json() == first.json()
        view = operator.get(f"/api/v1/worlds/{world_id}/military").json()
        assert view["mobilized"] == 3 and view["available_manpower"] == 57
        assert len(view["catalog"]) == 29 and not view["armies"][0]["units"]
        with sessions() as db:
            assert db.get(City, city_id).workforce == 57
            assert db.scalar(select(func.count()).select_from(UnitStack).where(UnitStack.world_id == world_id)) == 0
            before = copy.deepcopy(db.get(EconomyCheckpoint, (world_id, city_id)).payload)
            ledger_count = db.scalar(select(func.count()).select_from(Ledger).where(Ledger.city_id == city_id))
        for _ in range(3):
            assert operator.get(f"/api/v1/worlds/{world_id}/military").status_code == 200
        with sessions() as db:
            assert db.get(EconomyCheckpoint, (world_id, city_id)).payload == before
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.city_id == city_id)) == ledger_count
        advanced = admin_command(operator, f"/worlds/{world_id}/advance", {"seconds": 9000, "reason": "Complete real training and city upkeep"})
        assert advanced.status_code == 200, advanced.text
        view = operator.get(f"/api/v1/worlds/{world_id}/military").json()
        assert view["mobilized"] == 3 and view["available_manpower"] == 57
        assert view["armies"][0]["units"] == [{"unit": "frost_riflemen", "count": 3, "wound_milli": 0}]
        assert view["training"][0]["status"] == "completed"
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(UnitLedger.world_id == world_id)) == 1
            assert db.scalar(select(func.count()).select_from(Outbox).where(
                Outbox.world_id == world_id, Outbox.kind == "recruitment_completed")) == 1
            for balance in db.scalars(select(Balance).where(Balance.world_id == world_id, Balance.city_id == city_id)):
                assert db.scalar(select(func.sum(Ledger.delta)).where(Ledger.city_id == city_id,
                                                                      Ledger.resource == balance.resource)) == balance.amount


def test_cancel_refunds_fraction_and_releases_people_without_creating_troops() -> None:
    with player(admin=True) as operator:
        world_id, city_id = setup(operator)
        trained = recruit(operator, world_id, count=2)
        assert trained.status_code == 200, trained.text
        job_id = trained.json()["result"]["job_id"]
        cancelled = command(operator, f"/{world_id}/jobs/{job_id}/cancel", {})
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["result"]["refund"] == {"steel": 30000, "credits": 7500}
        view = operator.get(f"/api/v1/worlds/{world_id}/military").json()
        assert view["mobilized"] == 0 and view["available_manpower"] == 60
        assert not view["armies"][0]["units"]
        with sessions() as db:
            assert db.get(City, city_id).population == 100
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(UnitLedger.world_id == world_id)) == 0


def test_parallel_recruit_commands_cannot_double_book_a_facility_or_overreserve() -> None:
    with player(admin=True) as operator:
        world_id, city_id = setup(operator)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: recruit(operator, world_id, count=1), range(2)))
        assert sorted(result.status_code for result in results) == [200, 409]
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Job).where(
                Job.world_id == world_id, Job.kind == "recruitment", Job.status == "active")) == 1
            world, city = db.get(World, world_id), db.get(City, city_id)
            assert load_state(db, world, city, world_catalog(db, world)).mobilized == 1


def test_transfer_and_demobilization_conserve_counts_people_and_ledgers() -> None:
    with player(admin=True) as operator, player(admin=True) as stranger:
        world_id, city_id = setup(operator)
        assert recruit(operator, world_id).status_code == 200
        assert admin_command(operator, f"/worlds/{world_id}/advance", {"seconds": 9000, "reason": "Train units for conserved army transfer"}).status_code == 200
        view = operator.get(f"/api/v1/worlds/{world_id}/military").json()
        garrison_id = view["armies"][0]["id"]
        created = command(operator, f"/{world_id}/armies", {"name": "First Expedition"})
        assert created.status_code == 200, created.text
        field_id = created.json()["result"]["army_id"]
        body = {"source_id": garrison_id, "target_id": field_id, "unit": "frost_riflemen", "count": 2}
        key = uuid4()
        moved = command(operator, f"/{world_id}/armies/transfer", body, key)
        assert moved.status_code == 200, moved.text
        assert command(operator, f"/{world_id}/armies/transfer", body, key).json() == moved.json()
        assert command(operator, f"/{world_id}/armies/transfer", body).status_code == 409
        assert command(stranger, f"/{world_id}/join", {"city_name": "Other Army Owner", "faction": "foundry"}).status_code == 200
        assert command(stranger, f"/{world_id}/armies/transfer", body).status_code == 404
        released = command(operator, f"/{world_id}/armies/demobilize", {"army_id": field_id, "unit": "frost_riflemen", "count": 1})
        assert released.status_code == 200, released.text
        with sessions() as db:
            assert db.scalar(select(func.sum(UnitStack.count)).where(UnitStack.world_id == world_id)) == 2
            assert db.scalar(select(func.sum(UnitLedger.delta)).where(UnitLedger.world_id == world_id)) == 2
            assert db.get(City, city_id).population == 100 and db.get(City, city_id).workforce == 58
            for stack in db.scalars(select(UnitStack).where(UnitStack.world_id == world_id)):
                assert db.scalar(select(func.sum(UnitLedger.delta)).where(UnitLedger.world_id == world_id,
                    UnitLedger.army_id == stack.army_id, UnitLedger.unit == stack.unit)) == stack.count


def test_validation_rejects_forged_cost_faction_and_exhausted_training_workers() -> None:
    with player(admin=True) as operator:
        world_id, city_id = setup(operator)
        for payload, status in (({"unit": "leviathan", "count": 1}, 403), ({"unit": "unknown", "count": 1}, 422),
                                ({"unit": "frost_riflemen", "count": True}, 422), ({"unit": "frost_riflemen", "count": 60}, 409),
                                ({"unit": "frost_riflemen", "count": 1, "cost": {}}, 422)):
            response = command(operator, f"/{world_id}/military/recruit", {"plot": 2, **payload})
            assert response.status_code == status, response.text
        with sessions() as db:
            assert db.get(City, city_id).workforce == 60
            assert db.scalar(select(func.count()).select_from(Job).where(Job.world_id == world_id, Job.kind == "recruitment")) == 0


def test_crashed_completion_rolls_back_then_fresh_worker_commits_once() -> None:
    with player(admin=True) as operator:
        world_id, city_id = setup(operator)
        response = recruit(operator, world_id)
        assert response.status_code == 200, response.text
        job_id = UUID(response.json()["result"]["job_id"])
        with sessions.begin() as db:
            clock = db.get(WorldClock, world_id)
            clock.game_us += 9000 * 1000000
            target = clock.game_us
        with pytest.raises(RuntimeError, match="Simulated crash"):
            with sessions.begin() as db:
                world = db.scalar(select(World).where(World.id == world_id).with_for_update())
                settle_timeline(db, world, db.get(City, city_id), world_catalog(db, world), target)
                assert db.scalar(select(func.sum(UnitStack.count)).where(UnitStack.world_id == world_id)) == 3
                raise RuntimeError("Simulated crash before recruitment commit")
        with sessions() as db:
            assert db.get(Job, job_id).status == "active"
            assert db.scalar(select(func.count()).select_from(UnitStack).where(UnitStack.world_id == world_id)) == 0
        script = "from uuid import UUID; from app.worker import process_world; process_world(UUID('" + str(world_id) + "'))"
        for _ in range(2):
            subprocess.run([sys.executable, "-c", script], check=True, capture_output=True, text=True)
        with sessions() as db:
            assert db.get(Job, job_id).status == "completed"
            assert db.scalar(select(func.sum(UnitStack.count)).where(UnitStack.world_id == world_id)) == 3
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(UnitLedger.world_id == world_id)) == 1


def test_army_owner_and_world_foreign_keys_are_enforced_by_postgresql() -> None:
    with player(admin=True) as first, player(admin=True) as second:
        first_world, first_city = setup(first)
        second_world, second_city = setup(second)
        with sessions() as db:
            wrong_owner = db.get(City, second_city).account_id
            existing_army = db.scalar(select(Army.id).where(Army.world_id == first_world))
        with pytest.raises(IntegrityError):
            with sessions.begin() as db:
                db.add(Army(world_id=first_world, city_id=first_city, account_id=wrong_owner,
                              name="Invalid owner", kind="field", status="stationed"))
        with pytest.raises(IntegrityError):
            with sessions.begin() as db:
                db.add(UnitStack(world_id=second_world, army_id=existing_army, unit="frost_riflemen", count=1))


def test_ordinary_player_can_recruit_on_public_military_world_without_operator_controls() -> None:
    with player(admin=True) as operator, player() as ordinary:
        created = admin_command(operator, "/worlds", {"name": "Public Military", "mode": "public", "ruleset": "military-1",
                                                     "reason": "Ordinary-player military access regression"})
        world_id = UUID(created.json()["world_id"])
        joined = command(ordinary, f"/{world_id}/join", {"city_name": "Ordinary Recruiters", "faction": "foundry"})
        city_id = UUID(joined.json()["result"]["city_id"])
        assert command(ordinary, f"/{world_id}/city/construction", {"plot": 2, "building": "barracks"}).status_code == 200
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == world_id).with_for_update())
            clock = db.get(WorldClock, world_id)
            # Internal scenario fixture bypasses waits, not application ownership.
            clock.game_us, clock.wall_anchor, clock.paused = 3600 * 1000000, datetime.now(UTC), True
            settle_timeline(db, world, db.get(City, city_id), world_catalog(db, world), clock.game_us)
        response = recruit(ordinary, world_id, count=1)
        assert response.status_code == 200, response.text
        assert ordinary.get(f"/api/v1/worlds/{world_id}/military").json()["mobilized"] == 1
        assert admin_command(ordinary, f"/worlds/{world_id}/advance", {"seconds": 60, "reason": "Player time control must be rejected"}).status_code == 403


def test_transferring_wounded_units_cannot_heal_or_duplicate_them() -> None:
    with player(admin=True) as operator:
        world_id, _ = setup(operator)
        assert recruit(operator, world_id).status_code == 200
        assert admin_command(operator, f"/worlds/{world_id}/advance", {"seconds": 9000, "reason": "Train units for wound conservation"}).status_code == 200
        view = operator.get(f"/api/v1/worlds/{world_id}/military").json()
        source_id = UUID(view["armies"][0]["id"])
        created = command(operator, f"/{world_id}/armies", {"name": "Wound Transfer"})
        target_id = UUID(created.json()["result"]["army_id"])
        with sessions.begin() as db:
            db.get(UnitStack, (world_id, source_id, "frost_riflemen")).wound_milli = 90000
        body = {"source_id": str(source_id), "target_id": str(target_id), "unit": "frost_riflemen", "count": 1}
        assert command(operator, f"/{world_id}/armies/transfer", body).status_code == 200
        with sessions.begin() as db:
            assert db.get(UnitStack, (world_id, source_id, "frost_riflemen")).wound_milli == 90000
            db.get(UnitStack, (world_id, target_id, "frost_riflemen")).wound_milli = 20000
        assert command(operator, f"/{world_id}/armies/transfer", {**body, "count": 2}).status_code == 409
        with sessions() as db:
            stacks = list(db.scalars(select(UnitStack).where(UnitStack.world_id == world_id)))
            assert sum(stack.count for stack in stacks) == 3
            assert sum(stack.wound_milli for stack in stacks) == 110000


def test_long_paused_training_cannot_overflow_its_durable_wake_timestamp() -> None:
    with player(admin=True) as operator:
        world_id, city_id = setup(operator)
        response = recruit(operator, world_id)
        assert response.status_code == 200
        job_id = UUID(response.json()["result"]["job_id"])
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == world_id).with_for_update())
            city, catalog = db.get(City, city_id), world_catalog(db, world)
            job = db.get(Job, job_id)
            # Long-work scenario plus a broken facility formerly divided by one
            # nano-factor and exceeded PostgreSQL bigint, blocking every retry.
            job.remaining_work_us = 10000000000000
            db.get(Plot, (world_id, city_id, 2)).condition = 0
            state = replan_city(db, world, city, catalog)
            settled, _ = settle_timeline(db, world, city, catalog, state.time_us + 1000000)
            assert job.paused_reason == "facility"
            assert job.due_us == settled.plan.end_us < 2**63
            db.get(WorldClock, world_id).game_us = settled.time_us
        view = operator.get(f"/api/v1/worlds/{world_id}/military")
        assert view.status_code == 200, view.text
        assert view.json()["training"][0]["due_us"] is None
