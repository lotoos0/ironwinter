import copy
from unittest.mock import patch
from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.cities.models import City
from app.content import RESOURCE_IDS, catalog_id, load_catalog
from app.database import sessions
from app.economy.engine import Building, FACTOR, INVENTORY_DENOMINATOR as Q
from app.economy.kernel import settle_economy_timeline, work_orders
from app.economy.models import EconomyCheckpoint
from app.economy.persistence import load_state
from app.economy.timeline import WorkOrder, advance_timeline, research_factor, research_speed_bonus
from app.outposts.engine import State as RemoteState
from app.outposts.models import Outpost, OutpostLedger
from app.outposts.persistence import settle
from app.research.support import advance_supported
from app.simulation.models import Job
from app.weather.engine import HOUR_US
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_economy_engine import city
from tests.test_expeditions import advance_to
from tests.test_m4_progression import advance
from tests.test_outpost_transfers import established, order, times


def states(speed=1):
    state = city(speed=speed)
    state.faction, state.setting, state.automation = "iron_rail", 3, False
    state.buildings[0].level = 3
    state.buildings.append(Building(4, "research_institute", 1, 1))
    remote = RemoteState(state.seed, state.region, 0, "research", None, 1, 4,
                         {r: 500000 * Q for r in RESOURCE_IDS})
    return state, remote


@pytest.mark.parametrize("speed", [1, 5, 10])
def test_supported_research_is_exact_across_splits_and_bounded_joint_catchup(speed):
    catalog = load_catalog("research-posts-1")
    state, remote = states(speed)
    orders = [WorkOrder("study", 4, "research_institute", 1, 1, 0, 2 * HOUR_US,
                        kind="research", technology="hydroponics")]
    # Exactly one operating hour of steel, then zero support, without any mutation.
    remote.stocks["steel"] = 8000 * Q
    whole, full_post, full_jobs = copy.deepcopy(state), copy.deepcopy(remote), copy.deepcopy(orders)
    split, split_post, split_jobs = copy.deepcopy(state), copy.deepcopy(remote), copy.deepcopy(orders)
    bounded, bounded_post, bounded_jobs = copy.deepcopy(state), copy.deepcopy(remote), copy.deepcopy(orders)
    advance_supported(whole, catalog, full_jobs, [full_post], 3 * HOUR_US)
    for instant in [1, HOUR_US // 3, HOUR_US - 1, HOUR_US, HOUR_US + 1, 2 * HOUR_US, 3 * HOUR_US]:
        advance_supported(split, catalog, split_jobs, [split_post], instant)
    while bounded.time_us < 3 * HOUR_US:
        advance_supported(bounded, catalog, bounded_jobs, [bounded_post], 3 * HOUR_US, max_segments=1)
        assert bounded_post.time_us == bounded.time_us
    assert whole == split == bounded and full_post == split_post == bounded_post
    assert full_jobs == split_jobs == bounded_jobs
    assert full_jobs[0].completed_us == HOUR_US * 19 // 10
    assert whole.research_support_permille == 0 and full_post.stocks["steel"] == 0


def test_food_input_and_storage_constraints_control_real_support_and_combined_cap():
    catalog = load_catalog("research-posts-1")
    assert catalog_id(load_catalog("factions-1")) == "2de7315da9b2bf9a91cabd977ec18762b7db4cc0510997e4646b813f339e0ed8"
    for resource in ["food", "steel", "components"]:
        state, remote = states()
        remote.stocks[resource] = (4000000 * Q if resource == "components" else 0)
        advance_supported(state, catalog, [], [remote], 1)
        assert state.research_support_permille == 0
    state, remote = states()
    state.faction, remote.level = "foundry", 20
    completed = set()

    def include(name):
        for parent in catalog.research.technologies[name].requires:
            include(parent)
        completed.add(name)

    include("telemetry_analysis")
    state.researched = sorted(completed)
    advance_supported(state, catalog, [], [remote], 0)
    assert state.research_support_permille == 300
    assert research_speed_bonus(state, catalog) == 500
    assert research_speed_bonus(state, catalog, include_support=False) == 350


def test_actual_founding_supply_support_reads_and_rollback_are_time_aligned(monkeypatch):
    with player(admin=True) as operator, player() as stranger:
        with patch("app.worlds.service.secrets.randbits", return_value=46):
            wid, cid, aid, oid = established(operator, kind="research", ruleset="research-posts-1")
        assert stranger.get(f"/api/v1/worlds/{wid}/research").status_code == 404
        policy = {"setting": 1, "automation": True, "reserve_hours": 1,
                  "priorities": ["heating", "food", "civic", "industry", "construction", "extraction"]}
        configured = command(operator, f"/{wid}/city/survival", policy)
        assert configured.status_code == 200, configured.text
        # Let real production consume its finite startup steel before supplying.
        advance(operator, wid, 8 * 3600)
        built = command(operator, f"/{wid}/city/construction", {"plot": 5, "building": "research_institute"})
        assert built.status_code == 200, built.text
        advance(operator, wid, 1200)
        before = operator.get(f"/api/v1/worlds/{wid}/research").json()
        assert before["research_support_enabled"] and before["research_support_permille"] == 0
        begun = command(operator, f"/{wid}/research", {"technology": "hydroponics"})
        assert begun.status_code == 200, begun.text
        jid = UUID(begun.json()["result"]["job_id"])
        mid = order(operator, wid, aid, oid, "supply", goods={"steel": 30000, "food": 10000, "coal": 10000})
        arrival, _ = times(mid)
        with sessions() as db:
            world = db.get(World, wid)
            expected = load_state(db, world, db.get(City, cid), world_catalog(db, world))
            assert expected.research_support_permille == 0
            _, expected_orders = work_orders(db, world, db.get(City, cid))
            # Incoming cargo cannot accelerate any work before physical arrival.
            advance_timeline(expected, world_catalog(db, world), expected_orders, arrival)
            expected_order = next(row for row in expected_orders if row.identifier == str(jid))
        advance_to(wid, arrival)
        with sessions() as db:
            world, owned = db.get(World, wid), db.get(City, cid)
            catalog = world_catalog(db, world)
            state = load_state(db, world, owned, catalog)
            post = db.get(Outpost, oid)
            job = db.get(Job, jid)
            assert job.status == "active"
            assert (job.remaining_work_us, job.work_residual) == (expected_order.remaining_work_us, expected_order.work_residual)
            assert post.settled_us == db.get(EconomyCheckpoint, (wid, cid)).settled_us == state.time_us
            assert state.research_support_permille > 0
            factor = research_factor(state, catalog, 5)
            remaining, residual = job.remaining_work_us, job.work_residual
            window = min(60 * 1000000, remaining // 10, HOUR_US - state.time_us % HOUR_US - 1)
            assert window > 0
        advance_to(wid, arrival + window)
        # Between scheduled events the worker need not persist every second.
        # A read projects progress; the next authenticated command settles it.
        projected = operator.get(f"/api/v1/worlds/{wid}/research").json()
        projected_job = next(row for row in projected["jobs"] if row["id"] == str(jid))
        assert projected_job["remaining_work_us"] == remaining - (window * factor + residual) // FACTOR
        changed = command(operator, f"/{wid}/city/survival", policy)
        assert changed.status_code == 200, changed.text
        with sessions() as db:
            job = db.get(Job, jid)
            assert job.remaining_work_us == remaining - (window * factor + residual) // FACTOR
            post = db.get(Outpost, oid)
            saved = (post.settled_us, copy.deepcopy(post.stocks), copy.deepcopy(post.budget), job.remaining_work_us)
            ledger_count = db.scalar(select(func.count()).select_from(OutpostLedger).where(OutpostLedger.outpost_id == oid))
        for _ in range(3):
            assert operator.get(f"/api/v1/worlds/{wid}/research").json()["research_support_permille"] > 0
            assert operator.get(f"/api/v1/worlds/{wid}/outposts").status_code == 200
        with sessions() as db:
            post, job = db.get(Outpost, oid), db.get(Job, jid)
            assert saved == (post.settled_us, post.stocks, post.budget, job.remaining_work_us)
            assert db.scalar(select(func.count()).select_from(OutpostLedger).where(OutpostLedger.outpost_id == oid)) == ledger_count
        import app.research.support_persistence as persistence
        original = persistence.save

        def fail(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("simulated coupled commit interruption")

        monkeypatch.setattr(persistence, "save", fail)
        from app.npc.timeline import next_event
        with sessions() as db:
            event = next_event(db, db.get(World, wid))
            target = min(arrival + window + 1000000, event.due_us - 1) if event else arrival + window + 1000000
            assert target > arrival + window
        with pytest.raises(RuntimeError, match="coupled commit interruption"):
            with sessions.begin() as db:
                world = db.scalar(select(World).where(World.id == wid).with_for_update())
                db.get(WorldClock, wid).game_us = target
                settle_economy_timeline(db, world, db.get(City, cid), world_catalog(db, world), target)
        with sessions() as db:
            post = db.get(Outpost, oid)
            assert saved == (post.settled_us, post.stocks, post.budget, db.get(Job, jid).remaining_work_us)
        monkeypatch.setattr(persistence, "save", original)
        advance_to(wid, target)
        assert command(operator, f"/{wid}/city/survival", policy).status_code == 200
        with sessions() as db:
            assert db.get(Outpost, oid).settled_us == db.get(EconomyCheckpoint, (wid, cid)).settled_us == target
            assert db.get(Outpost, oid).stocks != saved[1]
        with sessions.begin() as db:
            with pytest.raises(RuntimeError, match="owning city"):
                settle(db, db.get(World, wid), world_catalog(db, db.get(World, wid)), db.get(Outpost, oid), target + HOUR_US)
        advance(operator, wid, 7200)
        with sessions() as db:
            assert db.get(Job, jid).status == "completed"
            assert db.get(Outpost, oid).settled_us == db.get(EconomyCheckpoint, (wid, cid)).settled_us
