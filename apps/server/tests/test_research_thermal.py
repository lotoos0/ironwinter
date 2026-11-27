import copy
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.content import Catalog, catalog_id, load_catalog
from app.economy.engine import Building, Trace, advance, release_plan
from app.economy.snapshot import export_snapshot, restore_snapshot
from app.economy.timeline import WorkOrder, advance_timeline, research_factor
from app.weather.engine import HOUR_US
from tests.test_economy_engine import city
from tests.test_city import command, player
from tests.test_research import setup
from tests.test_m4_progression import advance as advance_world
from app.database import sessions
from app.simulation.models import Job, ScheduledEvent
from sqlalchemy import select


def thermal_city(speed=1):
    state = city(speed=speed)
    state.automation, state.reserve_hours, state.setting = False, 1, 3
    state.buildings[0].level = 3
    state.buildings.extend([Building(4, "power_plant", 1, 1), Building(5, "research_institute", 1, 1)])
    return state


def test_thermal_catalog_preserves_prior_hashes_and_validates_modifier_caps():
    catalog = load_catalog("research-2")
    assert len(catalog.research.technologies) == 24
    assert catalog_id(load_catalog("research-1")) == "3984b85090d406ffc4794984874b4643655d1932ae3ea80890e4201906a620b5"
    for effect, value in [("unknown", 50), ("insulation_centi", 601),
                          ("research_speed_permille", 0), ("generator_coal_reduction_permille", -1)]:
        data = catalog.model_dump()
        data["research"]["technologies"]["layered_insulation"]["modifiers"] = {effect: value}
        with pytest.raises(ValidationError):
            Catalog.model_validate(data)
    data = catalog.model_dump()
    for name in ["layered_insulation", "thermal_mass"]:
        data["research"]["technologies"][name]["modifiers"] = {"insulation_centi": 600}
    capped = Catalog.model_validate(data)
    assert capped.research.modifier(["layered_insulation", "thermal_mass"], "insulation_centi") == 600


@pytest.mark.parametrize("speed", [1, 5, 10])
def test_efficiency_preserves_heat_and_electricity_but_reduces_real_coal_consumption(speed):
    catalog = load_catalog("research-2")
    ordinary = thermal_city(speed)
    efficient = copy.deepcopy(ordinary)
    efficient.researched = ["generator_calibration", "sealed_mains"]
    before = advance(ordinary, catalog, HOUR_US)
    after = advance(efficient, catalog, HOUR_US)
    assert after.consumed["coal"] < before.consumed["coal"]
    assert efficient.plan.power_available == ordinary.plan.power_available
    assert efficient.plan.core_temperature == ordinary.plan.core_temperature
    assert efficient.plan.temperatures == ordinary.plan.temperatures
    assert after.produced == before.produced
    assert efficient.total("coal") > ordinary.total("coal")
    insulated = thermal_city(speed)
    insulated.researched = ["layered_insulation"]
    advance(insulated, catalog, HOUR_US)
    assert insulated.plan.core_temperature == ordinary.plan.core_temperature + 100
    assert all(insulated.plan.temperatures[number] == temperature + 100
               for number, temperature in ordinary.plan.temperatures.items())


@pytest.mark.parametrize("speed", [1, 5, 10])
def test_thermal_completion_and_faster_research_are_exact_across_reads_and_checkpoints(speed):
    catalog = load_catalog("research-2")
    whole = thermal_city(speed)
    orders = [WorkOrder("thermal", 5, "research_institute", 1, 1, 0, HOUR_US // 4,
                        kind="research", technology="generator_calibration")]
    split, split_orders = copy.deepcopy(whole), copy.deepcopy(orders)
    advance_timeline(whole, catalog, orders, HOUR_US)
    for instant in [1, HOUR_US // 4 - 1, HOUR_US // 4, HOUR_US // 3, HOUR_US]:
        advance_timeline(split, catalog, split_orders, instant)
    assert split == whole and split_orders == orders
    assert orders[0].completed_us == HOUR_US // 4
    assert restore_snapshot(export_snapshot(whole, catalog), catalog) == whole
    baseline = thermal_city(speed)
    advance_timeline(baseline, catalog, [], HOUR_US)
    assert whole.total("coal") > baseline.total("coal")
    # Scientific method cannot accelerate its own unfinished research.
    science = thermal_city(speed)
    method = WorkOrder("method", 5, "research_institute", 1, 1, 0, HOUR_US // 4,
                       kind="research", technology="scientific_method")
    advance_timeline(science, catalog, [method], HOUR_US // 4)
    assert method.completed_us == HOUR_US // 4
    assert research_factor(science, catalog, 5) == 1_100_000_000
    next_job = WorkOrder("next", 5, "research_institute", 1, 1, science.time_us, HOUR_US // 4,
                         kind="research", technology="oil_distillation")
    divided, divided_job = copy.deepcopy(science), copy.deepcopy(next_job)
    advance_timeline(science, catalog, [next_job], HOUR_US)
    assert next_job.completed_us < HOUR_US // 2
    assert next_job.completed_us == HOUR_US // 4 + (HOUR_US // 4 * 10 + 10) // 11
    for instant in [HOUR_US // 4 + 1, HOUR_US // 3, HOUR_US // 2, HOUR_US]:
        advance_timeline(divided, catalog, [divided_job], instant)
    assert divided == science and divided_job == next_job
    release_plan(science, Trace())


@pytest.mark.parametrize("speed", [1, 5, 10])
def test_actual_thermal_and_scientific_research_updates_authoritative_queue_and_private_view(speed):
    with player(admin=True) as operator:
        wid = setup(operator, speed, ruleset="research-2")
        for name in ["generator_calibration", "scientific_method"]:
            reply = command(operator, f"/{wid}/research", {"technology": name})
            assert reply.status_code == 200, reply.text
            advance_world(operator, wid, 7200)
        view = operator.get(f"/api/v1/worlds/{wid}/research").json()
        assert view["modifiers"]["generator_coal_reduction_permille"] == 50
        assert view["modifiers"]["research_speed_permille"] == 100
        begun = command(operator, f"/{wid}/research", {"technology": "oil_distillation"})
        assert begun.status_code == 200, begun.text
        identifier = UUID(begun.json()["result"]["job_id"])
        with sessions() as db:
            job = db.get(Job, identifier)
            event = db.scalar(select(ScheduledEvent).where(ScheduledEvent.job_id == identifier,
                ScheduledEvent.world_id == wid, ScheduledEvent.done.is_(False)))
            assert job.status == "active" and event.due_us <= job.due_us
        advance_world(operator, wid, 7200)
        final = operator.get(f"/api/v1/worlds/{wid}/research").json()
        assert next(o for o in final["options"] if o["technology"] == "oil_distillation")["status"] == "completed"
        assert final["output_bonuses"]["oil"] == 100


def short_completion_probe():
    catalog = load_catalog("research-2")
    whole = thermal_city()
    whole.researched = ["scientific_method"]
    order = WorkOrder("short", 5, "research_institute", 1, 1, 0, 10,
                      kind="research", technology="oil_distillation")
    divided, divided_order = copy.deepcopy(whole), copy.deepcopy(order)
    advance_timeline(whole, catalog, [order], 100)
    for timestamp in [1, 3, 9, 10, 11, 100]:
        advance_timeline(divided, catalog, [divided_order], timestamp)
    assert whole == divided and order == divided_order
    assert order.completed_us == 10 and order.remaining_work_us == order.work_residual == 0
    assert whole.researched == ["oil_distillation", "scientific_method"]


def test_faster_research_caps_sub_microsecond_completion_without_negative_work():
    import subprocess
    import sys

    # The pre-fix loop could stop advancing time; contain that regression in a
    # bounded child so a failed test cannot hang the entire verification suite.
    result = subprocess.run([sys.executable, "-c",
        "from tests.test_research_thermal import short_completion_probe; short_completion_probe()"],
        capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
