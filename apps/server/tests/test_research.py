import copy
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.cities.models import Balance, City, Ledger
from app.cities.service import legal_quotes
from app.content import Catalog, catalog_id, load_catalog
from app.database import sessions
from app.economy.engine import Building, Trace, release_plan
from app.economy.snapshot import export_snapshot, restore_snapshot
from app.economy.timeline import WorkOrder, advance_timeline
from app.simulation.models import Job, Outbox
from app.worlds.models import WorldClock
from app.worker import process_world
from app.weather.engine import HOUR_US
from tests.test_city import admin_command, command, player
from tests.test_economy_engine import city
from tests.test_m4_progression import advance


def test_research_dag_rejects_cycles_unknown_resources_and_foreign_unlocks():
    catalog = load_catalog("research-1")
    assert len(catalog.research.technologies) == 16
    for mutate in (
        lambda c: c["research"]["technologies"]["coal_processing"]["requires"].append("steel_alloys"),
        lambda c: c["research"]["technologies"]["coal_processing"]["requires"].append("missing"),
        lambda c: c["research"]["technologies"]["coal_processing"]["output_permille"].update(missing=10),
        lambda c: c["research"]["technologies"]["coal_processing"].update(unlock_units=["atlas_automaton"]),
        lambda c: c["research"]["technologies"]["coal_processing"]["requires"].append("directorate_automation"),
    ):
        data = catalog.model_dump()
        mutate(data)
        with pytest.raises(ValidationError):
            Catalog.model_validate(data)
    assert catalog_id(load_catalog("outposts-1")) == "15eceb5d1c5ace07e7c62a3dc41519961abf74e53a1064c61388bbeb1c917e17"


def test_unique_facility_can_be_built_once_including_reserved_construction_plot():
    from app.cities.models import Plot
    catalog = load_catalog("research-1")
    plots = [Plot(number=0, ring=1, building="generator", level=1),
             Plot(number=1, ring=1, building="command_center", level=2),
             Plot(number=2, ring=1, building=None, level=0),
             Plot(number=3, ring=1, building=None, level=0)]
    assert "research_institute" in {q.building for q in legal_quotes(catalog, plots, plots[2])}
    plots[2].building = "research_institute"  # Reserved but not yet completed.
    assert "research_institute" not in {q.building for q in legal_quotes(catalog, plots, plots[3])}
    assert "generator" not in {q.building for q in legal_quotes(catalog, plots, plots[3])}
    assert "command_center" not in {q.building for q in legal_quotes(catalog, plots, plots[3])}


@pytest.mark.parametrize("speed", [1, 5, 10])
def test_exact_research_completion_effects_split_checkpoint_and_pause(speed):
    catalog = load_catalog("research-1")
    whole = city(speed=speed)
    whole.automation = False
    whole.setting = 3
    whole.buildings.append(Building(4, "research_institute", 1, 1))
    orders = [WorkOrder("study", 4, "research_institute", 1, 1, 0, HOUR_US // 4,
                        kind="research", technology="coal_processing")]
    divided, divided_orders = copy.deepcopy(whole), copy.deepcopy(orders)
    baseline = copy.deepcopy(whole)
    result = advance_timeline(whole, catalog, orders, HOUR_US)
    assert result.completed and whole.researched == ["coal_processing"]
    assert result.completed[0][1] > 0
    for instant in [1, HOUR_US // 4, HOUR_US // 2, HOUR_US]:
        advance_timeline(divided, catalog, divided_orders, instant)
    assert divided == whole and divided_orders == orders
    assert restore_snapshot(export_snapshot(whole, catalog), catalog) == whole
    control = advance_timeline(baseline, catalog, [], HOUR_US)
    assert result.economy.produced["coal"] > control.economy.produced["coal"]
    paused = city(speed=speed)
    paused.buildings.append(Building(4, "research_institute", 1, 1))
    paused.mobilized = 60
    stopped = copy.deepcopy(orders[0])
    stopped.completed_us, stopped.remaining_work_us = None, HOUR_US // 4
    advance_timeline(paused, catalog, [stopped], HOUR_US)
    assert stopped.paused_reason == "facility" and stopped.remaining_work_us == HOUR_US // 4
    release_plan(paused, Trace())
    paused.mobilized, paused.setting = 0, 3
    advance_timeline(paused, catalog, [stopped], 2 * HOUR_US)
    assert stopped.completed_us > HOUR_US


def setup(operator, speed=1, ruleset="research-1"):
    response = admin_command(operator, "/worlds", {"name": "Research Integration", "ruleset": ruleset,
        "mode": "development", "speed": speed, "reason": "Real research prerequisite and durability test"})
    assert response.status_code == 201, response.text
    wid = UUID(response.json()["world_id"])
    with sessions.begin() as db:
        clock = db.get(WorldClock, wid)
        clock.game_us, clock.paused = 0, True
    assert command(operator, f"/{wid}/join", {"faction": "foundry", "city_name": "Research Hearth"}).status_code == 200
    for plot, building in [(1, "command_center"), (4, "research_institute")]:
        response = command(operator, f"/{wid}/city/construction", {"plot": plot, "building": building})
        assert response.status_code == 200, response.text
        advance(operator, wid, 1200)
    return wid


@pytest.mark.parametrize("speed", [1, 5, 10])
def test_real_research_reservation_completion_private_reads_and_retry(speed):
    with player(admin=True) as operator, player() as stranger:
        wid = setup(operator, speed)
        path = f"/api/v1/worlds/{wid}/research"
        before = operator.get(path)
        assert before.status_code == 200, before.text
        assert stranger.get(path).status_code == 404
        assert command(stranger, f"/{wid}/research", {"technology": "coal_processing"}).status_code == 404
        assert command(operator, f"/{wid}/research", {"technology": "steel_alloys"}).json()["detail"] == "research_prerequisites"
        assert command(operator, f"/{wid}/research", {"technology": "consortium_engineering"}).status_code == 403
        key = uuid4()
        body = {"technology": "coal_processing", "expected_revision": before.json()["clock"]["revision"]}
        first = command(operator, f"/{wid}/research", body, key)
        assert first.status_code == 200, first.text
        assert command(operator, f"/{wid}/research", body, key).json() == first.json()
        assert command(operator, f"/{wid}/research", {"technology": "hydroponics"}).json()["detail"] == "research_capacity"
        jid = UUID(first.json()["result"]["job_id"])
        # Pure read projection never inserts completion rows or spends again.
        for _ in range(3):
            assert operator.get(path).json()["output_bonuses"]["coal"] == 0
        advance(operator, wid, 7200)
        process_world(wid)
        complete = operator.get(path).json()
        assert complete["output_bonuses"]["coal"] == 100
        assert next(o for o in complete["options"] if o["technology"] == "coal_processing")["status"] == "completed"
        assert command(operator, f"/{wid}/research", {"technology": "coal_processing"}).json()["detail"] == "technology_completed"
        process_world(wid)
        with sessions() as db:
            job = db.get(Job, jid)
            assert job.status == "completed" and job.technology == "coal_processing"
            assert db.scalar(select(func.count()).select_from(Outbox).where(Outbox.world_id == wid,
                Outbox.kind == "research_completed")) == 1
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == "research_reservation")) == len(job.cost)
        # Duplicate concurrent starts cannot create two queues or double spend.
        with ThreadPoolExecutor(max_workers=2) as executor:
            replies = list(executor.map(lambda _: command(operator, f"/{wid}/research", {"technology": "hydroponics"}), range(2)))
        assert sorted(r.status_code for r in replies) == [200, 409]
        active = next(j for j in operator.get(path).json()["jobs"] if j["status"] == "active")
        cancelled = command(operator, f"/{wid}/jobs/{active['id']}/cancel", {})
        assert cancelled.status_code == 200, cancelled.text
        assert operator.get(path).json()["output_bonuses"]["food"] == 0
        assert command(operator, f"/{wid}/research", {"technology": "hydroponics"}).status_code == 200


def test_real_dependency_chain_unlocks_unit_and_persists_through_fresh_worker():
    import subprocess
    import sys

    with player(admin=True) as operator:
        wid = setup(operator)
        assert command(operator, f"/{wid}/military/recruit", {"plot": 4, "unit": "mammoth", "count": 1}).json()["detail"] == "unit_research_locked"
        upgrade = command(operator, f"/{wid}/city/construction", {"plot": 4, "building": "research_institute"})
        assert upgrade.status_code == 200, upgrade.text
        advance(operator, wid, 1200)
        for name in ["coal_processing", "ore_sorting", "steel_alloys", "armored_chassis"]:
            reply = command(operator, f"/{wid}/research", {"technology": name})
            assert reply.status_code == 200, (name, reply.text)
            advance(operator, wid, 7200)
        before = operator.get(f"/api/v1/worlds/{wid}/research").json()
        assert before["output_bonuses"]["coal"] == before["output_bonuses"]["ore"] == before["output_bonuses"]["steel"] == 100
        result = subprocess.run([sys.executable, "-c", f"from app.worker import process_world; from uuid import UUID; process_world(UUID('{wid}'))"],
                                capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stderr
        after = operator.get(f"/api/v1/worlds/{wid}/research").json()
        # Response wall time changes; simulated state and revision must not.
        before["clock"].pop("server_time")
        after["clock"].pop("server_time")
        assert before == after
        option = next(o for o in operator.get(f"/api/v1/worlds/{wid}/military").json()["catalog"] if o["unit"] == "mammoth")
        assert option["research_unlocked"] and option["research_requirement"] == "armored_chassis"
        # Research unlock does not bypass the real recruitment facilities.
        assert command(operator, f"/{wid}/military/recruit", {"plot": 4, "unit": "mammoth", "count": 1}).json()["detail"] == "recruitment_prerequisites"


def test_research_rollback_and_read_projection_never_commit_effects():
    with player(admin=True) as operator:
        wid = setup(operator)
        with sessions() as db:
            cid = db.scalar(select(City.id).where(City.world_id == wid))
            amounts = {r: (b.amount, b.residual) for r in ["steel", "components", "credits"]
                       if (b := db.get(Balance, (wid, cid, r))) is not None}
        with patch("app.research.service.notify", side_effect=RuntimeError("simulated transaction interruption")):
            with pytest.raises(RuntimeError, match="simulated transaction interruption"):
                command(operator, f"/{wid}/research", {"technology": "coal_processing"})
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Job).where(Job.world_id == wid, Job.kind == "research")) == 0
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == "research_reservation")) == 0
            assert amounts == {r: (b.amount, b.residual) for r in amounts
                               if (b := db.get(Balance, (wid, cid, r))) is not None}
        begun = command(operator, f"/{wid}/research", {"technology": "coal_processing"})
        assert begun.status_code == 200, begun.text
        jid = UUID(begun.json()["result"]["job_id"])
        with sessions.begin() as db:
            db.get(WorldClock, wid).game_us += 7200 * 1000000  # Explicit crash-before-worker fixture.
        for _ in range(3):
            view = operator.get(f"/api/v1/worlds/{wid}/research")
            assert view.status_code == 200, view.text
            assert view.json()["output_bonuses"]["coal"] == 100
        with sessions() as db:
            assert db.get(Job, jid).status == "active"
            assert db.scalar(select(func.count()).select_from(Outbox).where(Outbox.world_id == wid,
                Outbox.kind == "research_completed")) == 0
        process_world(wid)
        with sessions() as db:
            assert db.get(Job, jid).status == "completed"
        # A concurrent building upgrade has its own queue; it must not consume
        # the research slot or construction crew on behalf of research.
        studying = command(operator, f"/{wid}/research", {"technology": "ore_sorting"})
        assert studying.status_code == 200, studying.text
        building = command(operator, f"/{wid}/city/construction", {"plot": 4, "building": "research_institute"})
        assert building.status_code == 200, building.text
        advance(operator, wid, 7200)
        state = operator.get(f"/api/v1/worlds/{wid}/research").json()
        assert state["facility_level"] == 2 and state["output_bonuses"]["ore"] == 100


def test_active_research_does_not_block_facility_repair_or_use_construction_slot():
    from app.cities.models import Plot
    from app.economy.kernel import replan_city
    from app.worlds.models import World
    from app.worlds.service import world_catalog

    with player(admin=True) as operator:
        wid = setup(operator)
        begun = command(operator, f"/{wid}/research", {"technology": "coal_processing"})
        assert begun.status_code == 200, begun.text
        with sessions.begin() as db:
            world = db.get(World, wid)
            city_row = db.scalar(select(City).where(City.world_id == wid))
            # Explicit structural-damage fixture isolates repair queue ownership.
            db.get(Plot, (wid, city_row.id, 4)).condition = 900
            db.flush()
            replan_city(db, world, city_row, world_catalog(db, world))
        repair = command(operator, f"/{wid}/city/repair", {"plot": 4, "expected_condition": 900})
        assert repair.status_code == 200, repair.text
        view = operator.get(f"/api/v1/worlds/{wid}/city").json()
        assert len([job for job in view["jobs"] if job["status"] == "active"]) == 1
        advance(operator, wid, 7200)
        with sessions() as db:
            assert db.get(Job, UUID(repair.json()["result"]["job_id"])).status == "completed"
            assert db.get(Job, UUID(begun.json()["result"]["job_id"])).status == "completed"
