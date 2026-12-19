import copy
import subprocess
import sys
from uuid import UUID

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.admin.models import AdminAudit
from app.admin.service import AdminCommand
from app.cities.models import Balance, City, Ledger
from app.content import load_catalog
from app.database import sessions
from app.economy.activation import activate_survival
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.models import EconomyCheckpoint, WorkforcePriority
from app.economy.persistence import load_state, plots_for, project_city, settle_city
from app.models import Account
from app.weather.engine import HOUR_US, weather_at
from app.weather.models import WeatherFront, WeatherRegion
from app.weather.persistence import save_weather
from app.worlds.models import CatalogVersion, World
from app.worlds.service import world_catalog
from tests.test_city import admin_command, command, player


def setup_development(operator, *, productive: bool = True) -> tuple[UUID, UUID, UUID]:
    result = admin_command(operator, "/worlds", {"name": "Survival Checkpoint", "mode": "development",
                                                "speed": 10, "reason": "Persistent survival integration setup"})
    assert result.status_code == 201, result.text
    world = result.json()["world_id"]
    joined = command(operator, f"/{world}/join", {"city_name": "Checkpoint Hearth", "faction": "foundry"})
    assert joined.status_code == 200
    if productive:
        for plot, building in ((2, "coal_mine"), (3, "greenhouse")):
            built = command(operator, f"/{world}/city/construction", {"plot": plot, "building": building})
            assert built.status_code == 200, built.text
        advanced = admin_command(operator, f"/worlds/{world}/advance", {
            "seconds": 600, "reason": "Finish foundation construction before activation"})
        assert advanced.status_code == 200
    email = operator.get("/api/v1/auth/session").json()["email"]
    with sessions() as db:
        actor = db.scalar(select(Account.id).where(Account.email == email))
        assert actor is not None
    return UUID(world), UUID(joined.json()["result"]["city_id"]), actor


def test_prefetched_plots_preserve_checkpoint_and_city_scope() -> None:
    with player(admin=True) as operator:
        world_id, city_id, actor_id = setup_development(operator)
        _, other_city, _ = setup_development(operator)
        with sessions.begin() as db:
            activate_survival(db, actor_id, world_id, AdminCommand(reason="Check projection isolation"))
        with sessions() as db:
            world = db.get_one(World, world_id)
            catalog = world_catalog(db, world)
            city = db.get_one(City, city_id)
            checkpoint = db.get_one(EconomyCheckpoint, (world_id, city_id))
            before = copy.deepcopy(checkpoint.payload)
            state = load_state(db, world, city, catalog, plots=plots_for(db, city))
            assert state == load_state(db, world, city, catalog)
            state.priorities.clear()
            assert checkpoint.payload == before
            foreign = plots_for(db, db.get_one(City, other_city))
            with pytest.raises(RuntimeError, match="Mismatched city plots"):
                load_state(db, world, city, catalog, plots=foreign)


def test_activation_is_explicit_audited_and_does_not_charge_legacy_time() -> None:
    with player(admin=True) as operator:
        world_id, city_id, actor_id = setup_development(operator)
        advanced = admin_command(operator, f"/worlds/{world_id}/advance", {
            "seconds": 12 * 86400, "reason": "Verify no retroactive foundation upkeep"})
        assert advanced.status_code == 200
        with sessions.begin() as db:
            world = db.get(World, world_id)
            assert world is not None
            old_catalog = world.catalog_id
            old_payload = copy.deepcopy(db.get(CatalogVersion, old_catalog).data)
            result = activate_survival(db, actor_id, world_id, AdminCommand(reason="Activate a versioned survival scenario"))
            city = db.get(City, city_id)
            assert city is not None
            state = load_state(db, world, city, world_catalog(db, world))
            assert state.time_us == result.result["activated_at_us"] > 12 * 24 * HOUR_US
            assert state.total("coal") == 5_000_000 * Q
            assert state.total("food") == 2_000_000 * Q
            assert db.get(CatalogVersion, old_catalog).data == old_payload
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(WeatherFront).where(WeatherFront.world_id == world_id)) == 4
            assert db.scalar(select(func.count()).select_from(WeatherRegion).where(WeatherRegion.world_id == world_id)) == 64
            assert db.scalar(select(func.count()).select_from(WorkforcePriority).where(WorkforcePriority.world_id == world_id)) == 6
            assert db.scalar(select(func.count()).select_from(AdminAudit).where(
                AdminAudit.world_id == world_id, AdminAudit.action == "development_survival_activated")) == 1


def test_projection_is_read_only_and_checkpoint_commit_is_exactly_repeatable() -> None:
    with player(admin=True) as operator:
        world_id, city_id, actor_id = setup_development(operator)
        with sessions.begin() as db:
            activate_survival(db, actor_id, world_id, AdminCommand(reason="Projection and persistence regression"))
        with sessions() as db:
            world, city = db.get(World, world_id), db.get(City, city_id)
            catalog = world_catalog(db, world)
            before = load_state(db, world, city, catalog)
            target = before.time_us + 12 * HOUR_US + 123
            projected, _ = project_city(db, world, city, catalog, target)
            assert not db.dirty
            assert db.get(EconomyCheckpoint, (world_id, city_id)).settled_us == before.time_us
            assert "stocks" not in db.get(EconomyCheckpoint, (world_id, city_id)).payload["state"]
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == world_id).with_for_update())
            city = db.get(City, city_id)
            actual, _ = settle_city(db, world, city, world_catalog(db, world), target)
            save_weather(db, world, target)
            assert actual == projected
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == world_id).with_for_update())
            city = db.get(City, city_id)
            restored = load_state(db, world, city, world_catalog(db, world))
            assert restored == projected
            ledger_count = db.scalar(select(func.count()).select_from(Ledger).where(Ledger.city_id == city_id))
            repeated, trace = settle_city(db, world, city, world_catalog(db, world), target)
            assert repeated == restored and trace.segments == 0
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.city_id == city_id)) == ledger_count
            for resource in restored.stocks:
                balance = db.get(Balance, (world_id, city_id, resource))
                assert balance.amount * Q + balance.residual == restored.stocks[resource]
                ledger_sum = db.scalar(select(func.sum(Ledger.delta)).where(Ledger.city_id == city_id, Ledger.resource == resource))
                assert ledger_sum == balance.amount
            latest = db.get(WeatherRegion, (world_id, city.region))
            assert latest.temperature == weather_at(world.seed, city.region, target).temperature
            front_times = [f.valid_from_us for f in db.scalars(select(WeatherFront).where(WeatherFront.world_id == world_id))]
            save_weather(db, world, 0)
            assert [f.valid_from_us for f in db.scalars(select(WeatherFront).where(WeatherFront.world_id == world_id))] == front_times


def test_crash_rollback_and_fresh_process_resume_preserve_exact_residuals() -> None:
    with player(admin=True) as operator:
        world_id, city_id, actor_id = setup_development(operator)
        with sessions.begin() as db:
            activate_survival(db, actor_id, world_id, AdminCommand(reason="Durable survival process restart regression"))
        with sessions() as db:
            world, city = db.get(World, world_id), db.get(City, city_id)
            before = load_state(db, world, city, world_catalog(db, world))
            target = before.time_us + 8 * HOUR_US + 999
            projected, _ = project_city(db, world, city, world_catalog(db, world), target)
        with pytest.raises(RuntimeError, match="Simulated crash"):
            with sessions.begin() as db:
                world = db.scalar(select(World).where(World.id == world_id).with_for_update())
                settle_city(db, world, db.get(City, city_id), world_catalog(db, world), target)
                raise RuntimeError("Simulated crash before commit")
        with sessions() as db:
            world = db.get(World, world_id)
            assert load_state(db, world, db.get(City, city_id), world_catalog(db, world)) == before
        code = ("from uuid import UUID; from sqlalchemy import select; from app.database import sessions; "
                "from app.worlds.models import World; from app.cities.models import City; "
                "from app.worlds.service import world_catalog; from app.economy.persistence import settle_city; "
                "db=sessions(); world=db.scalar(select(World).where(World.id==UUID('" + str(world_id) + "')).with_for_update()); "
                "settle_city(db,world,db.get(City,UUID('" + str(city_id) + "')),world_catalog(db,world)," + str(target) + "); db.commit(); db.close()")
        for _ in range(2):
            subprocess.run([sys.executable, "-c", code], check=True, timeout=30)
        with sessions() as db:
            world = db.get(World, world_id)
            assert load_state(db, world, db.get(City, city_id), world_catalog(db, world)) == projected


def test_activation_rejects_ordinary_actors_and_production_worlds() -> None:
    with player(admin=True) as operator, player() as ordinary:
        world_id, _, actor_id = setup_development(operator, productive=False)
        email = ordinary.get("/api/v1/auth/session").json()["email"]
        with sessions() as db:
            ordinary_id = db.scalar(select(Account.id).where(Account.email == email))
            with pytest.raises(HTTPException) as rejected:
                activate_survival(db, ordinary_id, world_id, AdminCommand(reason="Unauthorized survival activation test"))
            assert rejected.value.status_code == 403
        public = admin_command(operator, "/worlds", {"name": "Production Rules", "mode": "public", "reason": "Public content immutability regression"})
        with sessions() as db, pytest.raises(HTTPException) as rejected:
            activate_survival(db, actor_id, UUID(public.json()["world_id"]), AdminCommand(reason="Production catalog must not change"))
        assert rejected.value.status_code == 403


def test_checkpoint_and_residual_database_constraints() -> None:
    with player(admin=True) as operator:
        first, city_id, actor_id = setup_development(operator, productive=False)
        second, _, _ = setup_development(operator, productive=False)
        with sessions.begin() as db:
            activate_survival(db, actor_id, first, AdminCommand(reason="Cross-world checkpoint constraint test"))
        with sessions() as db, pytest.raises(IntegrityError):
            db.get(Balance, (first, city_id, "coal")).residual = Q
            db.commit()
        with sessions() as db, pytest.raises(IntegrityError):
            other = db.get(World, second)
            db.add(EconomyCheckpoint(world_id=second, city_id=city_id, catalog_id=other.catalog_id,
                                     settled_us=0, payload={}))
            db.commit()
        assert load_catalog("survival-1").survival is not None
