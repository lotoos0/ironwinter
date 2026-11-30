"""Finite M4 common-unit progression gate; not M5 faction or M10 balance certification."""

import json
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import City, Ledger, Plot
from app.database import sessions
from app.economy.persistence import load_state
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army, UnitStack
from app.npc.models import Camp
from app.outposts.models import Outpost
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from app.content import catalog_id, load_catalog
from app.worker import process_world
from tests.test_city import admin_command, command, player
from tests.test_outpost_persistence import scenario

FACTIONS = ("black_oil", "iron_rail", "eternal_flame", "foundry")


def advance(operator, wid, seconds):
    response = admin_command(
        operator,
        f"/worlds/{wid}/advance",
        {"seconds": seconds, "reason": "M4 reproducible common-unit progression measurement"},
    )
    assert response.status_code == 200, response.text
    for _ in range(64):
        city = operator.get(f"/api/v1/worlds/{wid}/city")
        assert city.status_code == 200, city.text
        if not city.json()["catching_up"]:
            return
        process_world(wid)
    raise AssertionError("Bounded worker did not finish progression catch-up")


def finish(operator, wid, mid):
    with sessions() as db:
        mission = db.get(Mission, mid)
        route = decode(mission)
        end = mission.started_us + route.duration_us
        current = db.get(WorldClock, wid).game_us
    if end > current:
        advance(operator, wid, (end - current + 999999) // 1000000 + 1)
    with sessions() as db:
        assert db.get(Mission, mid).status == "completed"


def sent(operator, wid, path, body):
    response = command(operator, f"/{wid}/{path}", body)
    assert response.status_code == 200, (path, response.text)
    return UUID(response.json()["result"]["mission_id"])


@pytest.mark.parametrize("faction", FACTIONS)
@pytest.mark.parametrize("speed", [1, 5, 10])
def test_common_unit_city_to_pve_outpost_progression_at_every_speed(faction, speed):
    seed = 912 + 100 * FACTIONS.index(faction) + speed
    carriers = {1: 1, 5: 2, 10: 4}[speed]
    with player(admin=True) as operator:
        # Fix only the server RNG for a NEW world: real camps/map/spawns use that seed.
        with patch("app.worlds.service.secrets.randbits", return_value=seed):
            wid, _ = scenario(
                operator, with_post=False, mode="development", speed=speed, faction=faction
            )
        assert (
            command(
                operator,
                f"/{wid}/city/survival",
                {
                    "setting": 1,
                    "automation": True,
                    "reserve_hours": 1,
                    "priorities": [
                        "heating",
                        "food",
                        "industry",
                        "civic",
                        "construction",
                        "extraction",
                    ],
                },
            ).status_code
            == 200
        )
        for plot, building in (
            (1, "command_center"),
            (2, "iron_mine"),
            (3, "steelworks"),
            (4, "vehicle_factory"),
            (5, "barracks"),
        ):
            response = command(
                operator, f"/{wid}/city/construction", {"plot": plot, "building": building}
            )
            assert response.status_code == 200, (building, response.text)
            advance(operator, wid, 1200)
        for plot, unit, count in ((4, "supply_crawler", carriers), (5, "frost_riflemen", 3)):
            response = command(
                operator, f"/{wid}/military/recruit", {"plot": plot, "unit": unit, "count": count}
            )
            assert response.status_code == 200, (unit, response.text)
            advance(operator, wid, 9000 * count if unit == "supply_crawler" else 5400)
        made = command(operator, f"/{wid}/armies", {"name": "Measured Pioneer Column"})
        assert made.status_code == 200, made.text
        aid = UUID(made.json()["result"]["army_id"])
        with sessions() as db:
            city = db.scalar(select(City).where(City.world_id == wid))
            city_id = city.id
            position = db.get(CityPosition, (wid, city_id))
            x, y = position.x, position.y
            garrison = db.scalar(select(Army).where(Army.world_id == wid, Army.kind == "garrison"))
            gid = garrison.id
        for unit, count in (("supply_crawler", carriers), ("frost_riflemen", 3)):
            moved = command(
                operator,
                f"/{wid}/armies/transfer",
                {"source_id": str(gid), "target_id": str(aid), "unit": unit, "count": count},
            )
            assert moved.status_code == 200, moved.text
        founder = sent(
            operator,
            wid,
            "outposts/found",
            {
                "army_id": str(aid),
                "kind": "mining",
                "name": "Measured Coal Reach",
                "x": x + 3,
                "y": y,
            },
        )
        finish(operator, wid, founder)
        with sessions() as db:
            oid = db.get(Mission, founder).outpost_id
            assert oid and db.get(Outpost, oid).crew == 4
        advance(operator, wid, 7200)
        collected = sent(
            operator,
            wid,
            "outposts/order",
            {"army_id": str(aid), "outpost_id": str(oid), "operation": "collect"},
        )
        finish(operator, wid, collected)
        with sessions() as db:
            coal = db.get(Mission, collected).delivered.get("coal", 0)
            assert coal > 0
        # Normal scouting and expeditions against unmodified authored nearby raiders.
        victories = []
        for offset in ((4, 4), (14 if x < 238 else -6, 4), (4, 14 if y < 238 else -6)):
            scout = sent(
                operator,
                wid,
                "missions/scout",
                {"army_id": str(aid), "x": x + offset[0], "y": y + offset[1]},
            )
            finish(operator, wid, scout)
            with sessions() as db:
                camp = db.scalar(
                    select(Camp).where(
                        Camp.world_id == wid, Camp.x == x + offset[0], Camp.y == y + offset[1]
                    )
                )
                assert camp is not None
                camp_id, stage = camp.id, camp.stage
            expedition = sent(
                operator,
                wid,
                "missions/expedition",
                {"army_id": str(aid), "camp_id": str(camp_id), "confirm_losses": True},
            )
            finish(operator, wid, expedition)
            with sessions() as db:
                mission = db.get(Mission, expedition)
                assert mission.outcome == "victory", (faction, speed, seed, mission.outcome)
                assert any(mission.delivered.values())
                victories.append({"stage": stage, "battle_id": str(mission.battle_id)})
            replay = operator.get(f"/api/v1/worlds/{wid}/reports/{mission.battle_id}/replay")
            assert replay.status_code == 200 and replay.json()["matches"]
            quote = operator.get(f"/api/v1/worlds/{wid}/city").json()
            if quote["balances"]["steel"] >= 46500:
                break
        upgrade = sent(
            operator,
            wid,
            "outposts/order",
            {
                "army_id": str(aid),
                "outpost_id": str(oid),
                "operation": "upgrade",
                "target_level": 2,
            },
        )
        finish(operator, wid, upgrade)
        with sessions() as db:
            city = db.get(City, city_id)
            post = db.get(Outpost, oid)
            clock = db.get(WorldClock, wid)
            world = db.get(World, wid)
            state = load_state(db, world, city, world_catalog(db, world))
            assert db.get(Mission, upgrade).outcome == "outpost_upgraded" and post.level == 2
            assert clock.speed == speed and city.population >= 95
            assert state.morale >= 700
            assert state.total("coal") > 0 and state.total("food") > 0
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(Ledger)
                    .where(Ledger.world_id == wid, Ledger.reason == "admin_development_grant")
                )
                == 0
            )
            minimum_condition = db.scalar(
                select(func.min(Plot.condition)).where(Plot.world_id == wid)
            )
            assert minimum_condition >= 900
            troops = {
                s.unit: s.count
                for s in db.scalars(
                    select(UnitStack).where(UnitStack.world_id == wid, UnitStack.army_id == aid)
                )
            }
            report = {
                "faction": faction,
                "speed": speed,
                "seed": seed,
                "simulation_us": clock.game_us,
                "population": city.population,
                "workforce": city.workforce,
                "minimum_condition": minimum_condition,
                "carriers_trained": carriers,
                "riflemen_trained": 3,
                "morale": state.morale,
                "coal_milli": state.total("coal") // Q,
                "food_milli": state.total("food") // Q,
                "elapsed_real_seconds": clock.game_us // (speed * 1000000),
                "surviving_units": troops,
                "post_level": post.level,
                "victories": victories,
                "collected_coal_q": coal,
                "world_id": str(wid),
                "reserve_real_hours": 1,
            }
        print("M4_PROGRESS_CASE " + json.dumps(report, sort_keys=True))


def test_authored_depot_and_automaton_encounters_use_real_tier_two_troops():
    with player(admin=True) as operator:
        with patch("app.worlds.service.secrets.randbits", return_value=46):
            wid, _ = scenario(operator, with_post=False, mode="development")
        for plot, building in ((1, "command_center"), (2, "barracks"), (2, "barracks")):
            built = command(
                operator, f"/{wid}/city/construction", {"plot": plot, "building": building}
            )
            assert built.status_code == 200, built.text
            advance(operator, wid, 1200)
        trained = command(
            operator, f"/{wid}/military/recruit", {"plot": 2, "unit": "iron_grenadiers", "count": 8}
        )
        assert trained.status_code == 200, trained.text
        advance(operator, wid, 72000)
        made = command(operator, f"/{wid}/armies", {"name": "Measured Salvage Expedition"})
        assert made.status_code == 200, made.text
        aid = UUID(made.json()["result"]["army_id"])
        with sessions() as db:
            city = db.scalar(select(City).where(City.world_id == wid))
            position = db.get(CityPosition, (wid, city.id))
            home = (position.x, position.y)
            garrison = db.scalar(select(Army).where(Army.world_id == wid, Army.kind == "garrison"))
            gid = garrison.id
        moved = command(
            operator,
            f"/{wid}/armies/transfer",
            {"source_id": str(gid), "target_id": str(aid), "unit": "iron_grenadiers", "count": 8},
        )
        assert moved.status_code == 200, moved.text
        for kind in ("abandoned_depot", "automaton_site"):
            with sessions() as db:
                camps = list(
                    db.scalars(select(Camp).where(Camp.world_id == wid, Camp.kind == kind))
                )
                camp = min(camps, key=lambda c: (abs(c.x - home[0]) + abs(c.y - home[1]), c.x, c.y))
                cid, x, y = camp.id, camp.x, camp.y
            scout = sent(operator, wid, "missions/scout", {"army_id": str(aid), "x": x, "y": y})
            finish(operator, wid, scout)
            expedition = sent(
                operator,
                wid,
                "missions/expedition",
                {"army_id": str(aid), "camp_id": str(cid), "confirm_losses": True},
            )
            finish(operator, wid, expedition)
            with sessions() as db:
                mission = db.get(Mission, expedition)
                assert mission.outcome == "victory" and any(mission.delivered.values())
                assert db.get(Camp, cid).phase == "ruins"
                battle_id = mission.battle_id
            replay = operator.get(f"/api/v1/worlds/{wid}/reports/{battle_id}/replay")
            assert replay.status_code == 200 and replay.json()["matches"]
        with sessions() as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(Ledger)
                    .where(Ledger.world_id == wid, Ledger.reason == "admin_development_grant")
                )
                == 0
            )


def test_new_default_has_m5_gameplay_and_retained_worlds_are_not_rewritten():
    with player(admin=True) as operator, player() as ordinary:
        legacy = admin_command(
            operator,
            "/worlds",
            {
                "name": "Retained foundation baseline",
                "ruleset": "foundation-1",
                "mode": "public",
                "reason": "Verify old world rules remain exact",
            },
        )
        assert legacy.status_code == 201, legacy.text
        legacy_id = UUID(legacy.json()["world_id"])
        created = operator.post(
            "/api/v1/admin/worlds",
            json={
                "name": "Accepted M5 Default",
                "speed": 5,
                "reason": "Verify the current M5 operator default",
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert created.status_code == 201, created.text
        wid = UUID(created.json()["world_id"])
        joined = command(
            ordinary, f"/{wid}/join", {"city_name": "Ordinary Pioneer", "faction": "iron_rail"}
        )
        assert joined.status_code == 200, joined.text
        overview = ordinary.get(f"/api/v1/worlds/{wid}/city").json()
        assert overview["world"]["catalog_id"] == catalog_id(load_catalog("civic-progression-1"))
        assert overview["clock"]["speed"] == 5
        assert (
            overview["survival"]
            and overview["military_available"]
            and overview["exploration_available"]
            and overview["outposts_available"]
        )
        assert ordinary.get(f"/api/v1/worlds/{wid}/outposts").json() == {
            "posts": [],
            "used_slots": 0,
            "maximum_slots": 0,
        }
        assert ordinary.get(f"/api/v1/worlds/{wid}/map").status_code == 200
        assert overview["research_available"] and overview["commanders_available"]
        research = ordinary.get(f"/api/v1/worlds/{wid}/research")
        assert research.status_code == 200 and len(research.json()["options"]) == 40
        roster = ordinary.get(f"/api/v1/worlds/{wid}/commanders")
        assert roster.status_code == 200
        assert roster.json()["rules"]["civic_rewards"] == {"research_xp": 120, "crafting_xp": 60}
        candidate = min(roster.json()["candidates"], key=lambda c: c["credits_milli"])
        recruited = command(ordinary, f"/{wid}/commanders/acquire", {"candidate_id": candidate["id"]})
        assert recruited.status_code == 200, recruited.text
        owned = ordinary.get(f"/api/v1/worlds/{wid}/commanders").json()["commanders"]
        assert len(owned) == 1 and owned[0]["id"] == candidate["id"]
        with sessions() as db:
            assert db.get(World, legacy_id).catalog_id == catalog_id(load_catalog("foundation-1"))
            assert (
                db.scalar(select(func.count()).select_from(Camp).where(Camp.world_id == legacy_id))
                == 0
            )
            assert (
                db.scalar(select(func.count()).select_from(Camp).where(Camp.world_id == wid)) == 721
            )
