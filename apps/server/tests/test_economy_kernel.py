import copy
import subprocess
import sys
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.admin.service import AdminCommand
from app.cities.models import City, Plot
from app.database import sessions
from app.economy.activation import activate_survival
from app.economy.engine import Trace, advance, change_stock, release_plan
from app.economy.kernel import project_timeline, replan_city, settle_timeline, settle_world
from app.economy.models import EconomyCheckpoint
from app.economy.persistence import load_state, save_state
from app.simulation.models import Job, Outbox, ScheduledEvent
from app.weather.engine import HOUR_US
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import player
from tests.test_economy_persistence import setup_development


def add_order(db, world, city, *, duration=HOUR_US // 2, kind="construction"):
    catalog = world_catalog(db, world)
    state = load_state(db, world, city, catalog)
    plot = db.get(Plot, (world.id, city.id, 4 if kind == "construction" else 2))
    if kind == "construction":
        plot.building = "coal_mine"
    else:
        plot.condition = 300
    job = Job(id=uuid4(), world_id=world.id, city_id=city.id, plot_number=plot.number,
              building=plot.building, target_level=1, status="active", started_us=state.time_us,
              due_us=state.time_us + duration, cost={}, remaining_work_us=duration, kind=kind)
    db.add(job)
    db.flush()
    db.add(ScheduledEvent(world_id=world.id, job_id=job.id, due_us=job.due_us, priority=0, done=False))
    db.flush()
    replan_city(db, world, city, catalog)
    return job


def test_projection_completion_is_read_only_and_atomic_settlement_is_exactly_once() -> None:
    with player(admin=True) as operator:
        world_id, city_id, actor = setup_development(operator)
        with sessions.begin() as db:
            activate_survival(db, actor, world_id, AdminCommand(reason="Timeline exact completion integration"))
            world, city = db.get(World, world_id), db.get(City, city_id)
            job = add_order(db, world, city)
            job_id, start = job.id, job.started_us
        with sessions() as db:
            world, city = db.get(World, world_id), db.get(City, city_id)
            projected, orders, trace = project_timeline(db, world, city, world_catalog(db, world), start + 3 * HOUR_US)
            assert trace.completed == [(str(job_id), start + HOUR_US // 2)]
            assert orders[0].completed_us == start + HOUR_US // 2
            assert not db.dirty and db.get(Job, job_id).status == "active"
            assert db.get(Plot, (world_id, city_id, 4)).level == 0
        for repeat in range(2):
            with sessions.begin() as db:
                world = db.scalar(select(World).where(World.id == world_id).with_for_update())
                city = db.get(City, city_id)
                actual, trace = settle_timeline(db, world, city, world_catalog(db, world), start + 3 * HOUR_US)
                assert actual == projected
                assert len(trace.completed) == (1 if repeat == 0 else 0)
        with sessions() as db:
            assert db.get(Job, job_id).status == "completed"
            assert db.get(Job, job_id).due_us == start + HOUR_US // 2
            assert db.get(Plot, (world_id, city_id, 4)).level == 1
            assert db.scalar(select(func.count()).select_from(Outbox).where(
                Outbox.world_id == world_id, Outbox.kind == "construction_completed")) == 3  # two foundation + this job
            assert db.scalar(select(ScheduledEvent.done).where(ScheduledEvent.job_id == job_id)) is True


def test_paused_crew_and_worker_hourly_checkpoints_do_not_write_on_every_poll() -> None:
    with player(admin=True) as operator:
        world_id, city_id, actor = setup_development(operator)
        with sessions.begin() as db:
            activate_survival(db, actor, world_id, AdminCommand(reason="Worker and paused job regression setup"))
            world, city = db.get(World, world_id), db.get(City, city_id)
            catalog = world_catalog(db, world)
            job = add_order(db, world, city)
            job_id = job.id
            state = load_state(db, world, city, catalog)
            trace = Trace()
            release_plan(state, trace)
            state.mobilized = 60
            part = advance(state, catalog, state.time_us)
            for key, value in part.ledger.items():
                trace.ledger[key] = trace.ledger.get(key, 0) + value
            save_state(db, world, city, catalog, state, trace)
            start = state.time_us
            assert not settle_world(db, world, catalog, start + 1, checkpoint_only=True)
            assert db.get(EconomyCheckpoint, (world_id, city_id)).settled_us == start
            assert not settle_world(db, world, catalog, start + 2 * HOUR_US, checkpoint_only=True)
            assert db.get(Job, job_id).paused_reason == "workforce"
            assert db.get(Job, job_id).remaining_work_us == HOUR_US // 2
            checkpoint = db.get(EconomyCheckpoint, (world_id, city_id))
            before = copy.deepcopy(checkpoint.payload)
            assert not settle_world(db, world, catalog, start + 2 * HOUR_US + 99, checkpoint_only=True)
            assert checkpoint.payload == before
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == world_id).with_for_update())
            city, catalog = db.get(City, city_id), world_catalog(db, world)
            state = load_state(db, world, city, catalog)
            trace = Trace()
            release_plan(state, trace)
            state.mobilized = 0
            save_state(db, world, city, catalog, state, trace)
            replan_city(db, world, city, catalog)
            assert not settle_world(db, world, catalog, start + 3 * HOUR_US)
            assert db.get(Job, job_id).status == "completed"


def test_repair_rolls_back_with_its_checkpoint_and_outbox_then_retries() -> None:
    with player(admin=True) as operator:
        world_id, city_id, actor = setup_development(operator)
        with sessions.begin() as db:
            activate_survival(db, actor, world_id, AdminCommand(reason="Repair crash rollback regression setup"))
            world, city = db.get(World, world_id), db.get(City, city_id)
            job = add_order(db, world, city, kind="repair")
            job_id, target = job.id, job.due_us
        with pytest.raises(RuntimeError, match="Crash"):
            with sessions.begin() as db:
                world = db.scalar(select(World).where(World.id == world_id).with_for_update())
                settle_timeline(db, world, db.get(City, city_id), world_catalog(db, world), target)
                assert db.get(Plot, (world_id, city_id, 2)).condition == 1000
                raise RuntimeError("Crash before transaction commit")
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == world_id).with_for_update())
            assert db.get(Job, job_id).status == "active"
            assert db.get(Plot, (world_id, city_id, 2)).condition == 300
            settle_timeline(db, world, db.get(City, city_id), world_catalog(db, world), target)
            assert db.get(Job, job_id).status == "completed"
            assert db.get(Plot, (world_id, city_id, 2)).condition == 1000
            assert db.scalar(select(func.count()).select_from(Outbox).where(
                Outbox.world_id == world_id, Outbox.kind == "repair_completed")) == 1


def test_fresh_worker_process_completes_survival_job_once_and_then_stays_idle() -> None:
    with player(admin=True) as operator:
        world_id, city_id, actor = setup_development(operator)
        with sessions.begin() as db:
            activate_survival(db, actor, world_id, AdminCommand(reason="Fresh survival worker restart regression"))
            world, city = db.get(World, world_id), db.get(City, city_id)
            job = add_order(db, world, city)
            job_id, target = job.id, job.started_us + 3 * HOUR_US
            expected, _, _ = project_timeline(db, world, city, world_catalog(db, world), target)
            # Internal fixture freezes wall drift only; no player time control.
            clock = db.get(WorldClock, world_id)
            clock.paused, clock.game_us, clock.wall_anchor = True, target, datetime.now(UTC)
        code = ("from uuid import UUID; from app.worker import process_world; "
                "process_world(UUID('" + str(world_id) + "'))")
        subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True)
        with sessions() as db:
            world, city = db.get(World, world_id), db.get(City, city_id)
            assert load_state(db, world, city, world_catalog(db, world)) == expected
            before = copy.deepcopy(db.get(EconomyCheckpoint, (world_id, city_id)).payload)
            assert db.get(Job, job_id).status == "completed"
            count = db.scalar(select(func.count()).select_from(Outbox).where(Outbox.world_id == world_id))
        subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True)
        with sessions() as db:
            assert db.get(EconomyCheckpoint, (world_id, city_id)).payload == before
            assert db.scalar(select(func.count()).select_from(Outbox).where(Outbox.world_id == world_id)) == count


def test_depleted_city_recovers_offline_with_exact_bounded_postgresql_settlement() -> None:
    with player(admin=True) as operator:
        world_id, city_id, actor = setup_development(operator)
        with sessions.begin() as db:
            activate_survival(db, actor, world_id, AdminCommand(reason="Offline exhausted city recovery regression"))
            world, city = db.get(World, world_id), db.get(City, city_id)
            catalog = world_catalog(db, world)
            state = load_state(db, world, city, catalog)
            trace = Trace()
            release_plan(state, trace)
            for resource in ("coal", "food"):
                change_stock(state, resource, -state.stocks[resource], "scenario_setup", trace)
            save_state(db, world, city, catalog, state, trace)
            start = state.time_us
            expected, _, _ = project_timeline(db, world, city, catalog, start + 80 * HOUR_US, max_segments=10000)
            assert expected.total("coal") > 0 and expected.total("food") > 0
        calls = 0
        while True:
            with sessions.begin() as db:
                world = db.scalar(select(World).where(World.id == world_id).with_for_update())
                actual, _ = settle_timeline(db, world, db.get(City, city_id), world_catalog(db, world),
                                            start + 80 * HOUR_US, max_segments=8)
                calls += 1
                if actual.time_us == start + 80 * HOUR_US:
                    assert actual == expected and actual.population >= 20
                    break
                assert calls < 100
        assert calls > 1
