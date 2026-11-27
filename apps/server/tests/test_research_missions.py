from dataclasses import asdict
from unittest.mock import patch

import pytest
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select

from app.cities.models import City, Ledger
from app.combat.engine import Stack
from app.combat.snapshot import fingerprint
from app.content import catalog_id, load_catalog
from app.database import sessions
from app.exploration.mission_queue import decode, dispatch_plan, plan_adapter
from app.exploration.mission_stock import current_vision, save_stock, stock_state
from app.exploration.missions import Mission
from app.exploration.travel import TravelModifiers, TravelPlan, plan_return, plan_travel
from app.exploration.geography import region
from app.military.models import Army, UnitStack
from app.weather.engine import HOUR_US, weather_at
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_m4_progression import advance
from tests.test_scout_missions import prepared, send
from tests.test_outpost_founding import prepared as carrier, send as found


def test_full_research_tree_has_six_functional_branches_and_preserves_previous_catalog():
    catalog = load_catalog("research-3")
    nodes = catalog.research.technologies
    assert len(nodes) == 40
    assert {n.branch for n in nodes.values()} == {"industrial", "thermal", "military", "logistics", "science", "intelligence"}
    assert all(n.modifiers or n.output_permille or n.unlock_units for n in nodes.values())
    assert catalog_id(load_catalog("research-2")) == "fca4b438f82da7b00ea25fb0becd0494b3b407813af30aad7e677c40189e576e"
    assert catalog.research.unit_requirement("scout_balloon") == "recon_aeronautics"
    assert catalog.research.modifier(list(nodes), "mission_vision_tiles") == 2


def test_frozen_travel_effects_change_real_costs_cargo_timing_and_vision():
    catalog = load_catalog("research-3")
    stacks = (Stack("carrier", "supply_crawler", 2),)
    args = (46, catalog.exploration, catalog.military, stacks, (18, 18), (19, 18), 0)
    ordinary = plan_travel(*args)
    effects = TravelModifiers(cargo_permille=100, fuel_reduction_permille=50, speed_permille=50, vision_tiles=2)
    better = plan_travel(*args, modifiers=effects)
    assert better.cargo_milli == ordinary.cargo_milli * 1100 // 1000
    assert better.fuel_per_hour == (ordinary.fuel_per_hour * 950 + 999) // 1000
    assert better.duration_us < ordinary.duration_us and better.costs["fuel"] < ordinary.costs["fuel"]
    assert better.vision == ordinary.vision + 2
    assert better.speed == ordinary.speed  # Base speed; fractional improvement is in timing/effects.
    returning = plan_return(46, catalog.exploration, catalog.military, stacks, (19, 18), (18, 18),
                            better.durations_us[0], modifiers=effects)
    assert returning.modifiers == effects and returning.cargo_milli == better.cargo_milli
    assert TypeAdapter(TravelPlan).validate_json(plan_adapter.dump_json(better), strict=True) == better
    # Use a real authored low-resistance air unit in genuinely cold geography;
    # intelligence bonuses must reduce exposure, not just change the UI value.
    seed = next(seed for seed in range(128) if weather_at(seed, region((19, 18)), 0).temperature < -30)
    balloon = (Stack("balloon", "scout_balloon", 1),)
    cold = plan_travel(seed, catalog.exploration, catalog.military, balloon, (18, 18), (19, 18), 0)
    sheltered = plan_travel(seed, catalog.exploration, catalog.military, balloon, (18, 18), (19, 18), 0,
                            modifiers=TravelModifiers(frost_resistance=20, vision_tiles=2))
    assert sheltered.duration_us < cold.duration_us and sheltered.vision == 6
    with pytest.raises((ValueError, ValidationError)):
        TravelModifiers(cargo_permille=501)
    with pytest.raises((ValueError, ValidationError)):
        TravelModifiers(vision_tiles=True)
    # Old stored payloads have no effect field. Decode defaults without rewriting
    # the hash or original data, preserving existing durable missions.
    legacy = asdict(ordinary)
    legacy.pop("modifiers")
    original_hash = fingerprint(legacy)
    from app.content import canonical
    decoded = TypeAdapter(TravelPlan).validate_json(canonical(legacy), strict=True)
    assert decoded.modifiers == TravelModifiers() and fingerprint(legacy) == original_hash


def build_institute(operator, wid, *, plot=3):
    for number, building in [(1, "command_center"), (plot, "research_institute")]:
        response = command(operator, f"/{wid}/city/construction", {"plot": number, "building": building})
        assert response.status_code == 200, response.text
        advance(operator, wid, 1200)


def learn(operator, wid, technology):
    response = command(operator, f"/{wid}/research", {"technology": technology})
    assert response.status_code == 200, response.text
    advance(operator, wid, 7200)
    option = next(o for o in operator.get(f"/api/v1/worlds/{wid}/research").json()["options"] if o["technology"] == technology)
    assert option["status"] == "completed"


def finish_return(operator, wid, mid):
    with sessions() as db:
        mission = db.get(Mission, mid)
        plan = decode(mission)
        end = mission.due_us + sum(plan.durations_us[mission.step + 1:])
        now = db.get(WorldClock, wid).game_us
    advance(operator, wid, max(1, (end - now + 999999) // 1000000 + 1))
    with sessions() as db:
        assert db.get(Mission, mid).status == "completed"


@pytest.mark.parametrize("speed", [1, 5, 10])
def test_learning_during_a_real_mission_cannot_change_its_vision_or_recall_effects(speed):
    with player(admin=True) as operator:
        with patch("app.worlds.service.secrets.randbits", return_value=46):
            wid, cid, aid, _, body = prepared(operator, ruleset="research-3", speed=speed)
        build_institute(operator, wid)
        body["x"] = body["x"] + 35 if body["x"] < 215 else body["x"] - 45
        studying = command(operator, f"/{wid}/research", {"technology": "field_optics"})
        assert studying.status_code == 200, studying.text
        mid = send(operator, wid, body)
        with sessions() as db:
            original = db.get(Mission, mid).plan_hash
        advance(operator, wid, 7200)
        assert operator.get(f"/api/v1/worlds/{wid}/research").json()["modifiers"]["mission_vision_tiles"] == 1
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status != "completed" and mission.plan_hash == original
            world = db.get(World, wid)
            assert dispatch_plan(mission).modifiers.vision_tiles == 0
            assert current_vision(db, world, world_catalog(db, world), mission) == 2
        # Depending on terrain the patrol may already be returning; the original
        # snapshot is fixed either way. Explicitly recall only while outbound.
        with sessions() as db:
            outbound = db.get(Mission, mid).status == "outbound"
        if outbound:
            recalled = command(operator, f"/{wid}/missions/{mid}/recall", {})
            assert recalled.status_code == 200, recalled.text
            with sessions() as db:
                next_due = db.get(Mission, mid).due_us
                now = db.get(WorldClock, wid).game_us
            advance(operator, wid, (next_due - now + 999999) // 1000000 + 1)
            with sessions() as db:
                assert decode(db.get(Mission, mid)).modifiers.vision_tiles == 0
        finish_return(operator, wid, mid)
        quote = operator.get(f"/api/v1/worlds/{wid}/missions/quote", params=body)
        assert quote.status_code == 200, quote.text
        assert quote.json()["modifiers"]["vision_tiles"] == 1 and quote.json()["vision"] == 3
        with sessions() as db:
            assert db.scalar(select(Ledger.id).where(Ledger.world_id == wid, Ledger.reason == "admin_development_grant")) is None


def test_actual_carrier_research_survives_attrition_and_recalled_founding_crew_bulk():
    with player(admin=True) as operator:
        with patch("app.worlds.service.secrets.randbits", return_value=46):
            wid, cid, aid, body = carrier(operator, recruits=2, ruleset="research-3")
        # The shared helper deliberately transfers one trained carrier. Move
        # the second through the real command before exercising a one-unit loss.
        with sessions() as db:
            garrison = db.scalar(select(Army).where(Army.world_id == wid, Army.city_id == cid, Army.kind == "garrison"))
            gid = str(garrison.id)
        moved = command(operator, f"/{wid}/armies/transfer", {"source_id": gid, "target_id": str(aid),
            "unit": "supply_crawler", "count": 1})
        assert moved.status_code == 200, moved.text
        with sessions() as db:
            assert db.get(UnitStack, (wid, aid, "supply_crawler")).count == 2
        assert command(operator, f"/{wid}/city/survival", {"setting": 1, "automation": True,
            "reserve_hours": 1, "priorities": ["heating", "food", "civic", "industry", "construction", "extraction"]}).status_code == 200
        response = command(operator, f"/{wid}/city/construction", {"plot": 5, "building": "research_institute"})
        assert response.status_code == 200, response.text
        advance(operator, wid, 1200)
        for name in ["cargo_packing", "oil_distillation", "fuel_injection"]:
            learn(operator, wid, name)
        mid = found(operator, wid, body)
        with sessions.begin() as db:
            mission = db.get(Mission, mid)
            plan = decode(mission)
            assert plan.modifiers.cargo_permille == 100 and plan.modifiers.fuel_reduction_permille == 50
            # Explicit starvation fixture exercises actual attrition, not fake units.
            stock = stock_state(mission, plan)
            stock.hungry_us = HOUR_US
            mission.supplies = {**mission.supplies, "food": 0}
            save_stock(mission, stock)
            next_due = mission.due_us
            now = db.get(WorldClock, wid).game_us
        assert command(operator, f"/{wid}/missions/{mid}/recall", {}).status_code == 200
        advance(operator, wid, (next_due - now + 999999) // 1000000 + 1)
        with sessions() as db:
            mission = db.get(Mission, mid)
            plan = decode(mission)
            world = db.get(World, wid)
            catalog = world_catalog(db, world)
            unit = catalog.military.units["supply_crawler"]
            assert db.get(UnitStack, (wid, aid, "supply_crawler")).count == 1
            assert plan.modifiers.cargo_permille == 100 and plan.modifiers.fuel_reduction_permille == 50
            stock = stock_state(mission, plan)
            assert stock.cargo_milli == unit.cargo * 1100 - 4 * catalog.outposts.crew_bulk_milli
            assert stock.fuel_rate == (unit.fuel_per_hour * 950 + 999) // 1000
            assert stock.food_rate == unit.food_per_hour + 4 * catalog.survival.food_per_person_hour
        finish_return(operator, wid, mid)
        with sessions() as db:
            assert db.get(City, cid).population == 100 - unit.manpower
            assert db.get(Mission, mid).personnel == 0
