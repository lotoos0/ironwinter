import subprocess
import sys
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.cities.models import City, Ledger
from app.content import Catalog, catalog_id, load_catalog
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.outposts.engine import advance
from app.outposts.models import Outpost, OutpostLedger
from app.outposts.persistence import load, settle
from app.weather.engine import HOUR_US
from app.worlds.models import CatalogVersion, World, WorldClock
from app.worlds.service import world_catalog
from app.worker import process_world
from tests.test_city import admin_command, command, player
from tests.test_outpost_engine import rules


def scenario(operator, *, with_post=True, mode="public"):
    created = admin_command(
        operator,
        "/worlds",
        {
            "name": "Remote persistence fixture",
            "speed": 1,
            "mode": mode,
            "ruleset": "expeditions-1",
            "reason": "Remote production persistence integration fixture",
        },
    )
    assert created.status_code == 201, created.text
    wid = UUID(created.json()["world_id"])
    # No player has joined: install a fixture-only successor snapshot before city creation.
    # This is not a production activation API or a change to an existing playable catalog.
    with sessions.begin() as db:
        data = load_catalog("expeditions-1").model_dump(exclude_unset=True)
        data.update(version="outposts-test-1", outposts=rules().model_dump())
        catalog = Catalog.model_validate(data)
        version = catalog_id(catalog)
        if db.get(CatalogVersion, version) is None:
            db.add(CatalogVersion(id=version, data=catalog.model_dump(exclude_unset=True)))
            db.flush()
        world = db.get(World, wid)
        world.catalog_id = version
        clock = db.get(WorldClock, wid)
        clock.game_us, clock.paused = 0, True  # Explicit isolated deterministic fixture.
    joined = command(operator, f"/{wid}/join", {"faction": "foundry", "city_name": "Remote Hearth"})
    assert joined.status_code == 200, joined.text
    oid = uuid4()
    if not with_post:
        return wid, oid
    with sessions.begin() as db:
        city = db.scalar(select(City).where(City.world_id == wid))
        db.add(
            Outpost(
                id=oid,
                world_id=wid,
                city_id=city.id,
                account_id=city.account_id,
                catalog_id=version,
                name="Fixture Ore Station",
                kind="mining",
                x=1,
                y=1,
                region=0,
                deposit="ore",
                level=1,
                crew=4,
                created_us=0,
                settled_us=0,
                stocks={
                    r: 500000 * Q
                    for r in (
                        "coal",
                        "oil",
                        "ore",
                        "steel",
                        "fuel",
                        "food",
                        "components",
                        "credits",
                    )
                },
                budget={},
            )
        )
    return wid, oid


def test_remote_worker_restart_partial_budget_ledger_and_transaction_rollback() -> None:
    with player(admin=True) as operator:
        wid, oid = scenario(operator)
        with sessions() as db:
            world = db.get(World, wid)
            catalog = world_catalog(db, world)
            original = load(world, catalog, db.get(Outpost, oid))
        expected = original
        assert not advance(expected, catalog.outposts.definitions[expected.kind], 200, 6 * HOUR_US)
        with pytest.raises(RuntimeError, match="crash"):
            with sessions.begin() as db:
                world = db.get(World, wid)
                outpost = db.get(Outpost, oid)
                assert not settle(db, world, world_catalog(db, world), outpost, HOUR_US // 3)
                raise RuntimeError("crash before commit")
        with sessions() as db:
            assert db.get(Outpost, oid).settled_us == 0
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(OutpostLedger)
                    .where(OutpostLedger.world_id == wid)
                )
                == 0
            )
        with sessions.begin() as db:
            world = db.get(World, wid)
            outpost = db.get(Outpost, oid)
            assert settle(db, world, world_catalog(db, world), outpost, 6 * HOUR_US, max_segments=1)
            assert outpost.settled_us == HOUR_US
            assert not settle(db, world, world_catalog(db, world), outpost, HOUR_US + 12345)
            assert outpost.budget
            db.get(WorldClock, wid).game_us = 6 * HOUR_US
        # A fresh interpreter consumes the stored partial budget, not a cached State.
        subprocess.run(
            [
                sys.executable,
                "-c",
                "from uuid import UUID; "
                "from app.worker import process_world; "
                f"process_world(UUID('{wid}'))",
            ],
            check=True,
            timeout=30,
        )
        with sessions() as db:
            # Six hours triggers 625 camp growth events. The bounded shared queue
            # must finish before remote stores can be advanced past that boundary.
            assert db.get(Outpost, oid).settled_us == HOUR_US + 12345
        subprocess.run(
            [
                sys.executable,
                "-c",
                "from uuid import UUID; "
                "from app.worker import process_world; "
                f"[process_world(UUID('{wid}')) for _ in range(8)]",
            ],
            check=True,
            timeout=30,
        )
        with sessions() as db:
            world = db.get(World, wid)
            outpost = db.get(Outpost, oid)
            assert outpost.settled_us == expected.time_us
            assert outpost.stocks == expected.stocks
            entries = list(db.scalars(select(OutpostLedger).where(OutpostLedger.world_id == wid)))
            for resource, amount in expected.stocks.items():
                assert (
                    sum(e.delta for e in entries if e.resource == resource) == amount // Q - 500000
                )
            count = len(entries)
            # Remote production is not silently delivered to the city.
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(Ledger)
                    .where(Ledger.world_id == wid, Ledger.reason == "outpost_collection")
                )
                == 0
            )
        process_world(wid)
        with sessions() as db:
            assert db.get(Outpost, oid).stocks == expected.stocks
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(OutpostLedger)
                    .where(OutpostLedger.world_id == wid)
                )
                == count
            )


def test_remote_same_world_owner_catalog_and_unique_tile_constraints() -> None:
    with player(admin=True) as first, player(admin=True) as second:
        wid, oid = scenario(first)
        other_wid, other_oid = scenario(second)
        with sessions() as db:
            row = db.get(Outpost, oid)
            other = db.get(Outpost, other_oid)
            payload = {c.name: getattr(row, c.name) for c in Outpost.__table__.columns}
            other_owner, other_city = other.account_id, other.city_id
            wrong_catalog = load_catalog("military-1")
        for mutation in (
            {"account_id": other_owner, "city_id": other_city, "x": 2},
            {"catalog_id": catalog_id(wrong_catalog), "x": 3},
            {},
            {"x": 4, "stocks": {**payload["stocks"], "coal": -1}},
            {"x": 5, "stocks": {**payload["stocks"], "coal": 0.5}},
            {"x": 6, "stocks": {"coal": 0}},
        ):
            with pytest.raises(IntegrityError):
                with sessions.begin() as db:
                    db.add(Outpost(**{**payload, "id": uuid4(), **mutation}))
                    db.flush()
        with sessions() as db:
            with pytest.raises(RuntimeError, match="world"):
                load(
                    db.get(World, other_wid),
                    world_catalog(db, db.get(World, other_wid)),
                    db.get(Outpost, oid),
                )
            world = db.get(World, wid)
            row = db.get(Outpost, oid)
            row.region = 1
            with pytest.raises(RuntimeError, match="geography"):
                load(world, world_catalog(db, world), row)
