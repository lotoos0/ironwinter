from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import Balance, City, Ledger
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.persistence import load_state
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import save_stock, stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition, Observation
from app.exploration.geography import region, tile
from app.military.models import Army, UnitStack
from app.outposts.models import Outpost, OutpostLedger
from app.worlds.models import World
from app.worlds.service import world_catalog
from app.worker import process_world
from tests.test_city import admin_command, command, player
from tests.test_expeditions import advance_to
from tests.test_outpost_persistence import scenario


def prepared(operator, *, recruits=1, world_id=None, ruleset="outposts-1", faction="foundry"):
    if world_id is None:
        wid, _ = scenario(operator, with_post=False, mode="development", ruleset=ruleset, faction=faction)
    else:
        wid = world_id
        joined = command(
            operator, f"/{wid}/join", {"faction": "foundry", "city_name": "Second Claim Hearth"}
        )
        assert joined.status_code == 200, joined.text
    overview = operator.get(f"/api/v1/worlds/{wid}/city")
    assert overview.status_code == 200, overview.text
    owned_city_id = UUID(overview.json()["id"])
    with sessions() as db:
        city = db.get(City, owned_city_id)
        city_id = city.id
        position = db.get(CityPosition, (wid, city.id))
        point = (position.x + 3, position.y)
    for number, building in (
        (1, "command_center"),
        (2, "iron_mine"),
        (3, "steelworks"),
        (4, "vehicle_factory"),
    ):
        built = command(
            operator, f"/{wid}/city/construction", {"plot": number, "building": building}
        )
        assert built.status_code == 200, built.text
        advanced = admin_command(
            operator,
            f"/worlds/{wid}/advance",
            {"seconds": 1200, "reason": "Finish actual outpost support construction"},
        )
        assert advanced.status_code == 200, advanced.text
        if advanced.json()["result"]["catching_up"]:
            for _ in range(8):
                process_world(wid)
    trained = command(
        operator,
        f"/{wid}/military/recruit",
        {"plot": 4, "unit": "supply_crawler", "count": recruits},
    )
    # Route name follows the existing recruitment API; no fixture units are granted.
    assert trained.status_code == 200, trained.text
    advanced = admin_command(
        operator,
        f"/worlds/{wid}/advance",
        {"seconds": 9000 * recruits, "reason": "Finish actual supply crawler training"},
    )
    assert advanced.status_code == 200, advanced.text
    for _ in range(8):
        process_world(wid)
    made = command(operator, f"/{wid}/armies", {"name": "Outpost Carrier"})
    assert made.status_code == 200, made.text
    army_id = UUID(made.json()["result"]["army_id"])
    with sessions() as db:
        garrison = db.scalar(
            select(Army).where(
                Army.world_id == wid, Army.city_id == city_id, Army.kind == "garrison"
            )
        )
        garrison_id = garrison.id
    moved = command(
        operator,
        f"/{wid}/armies/transfer",
        {
            "source_id": str(garrison_id),
            "target_id": str(army_id),
            "unit": "supply_crawler",
            "count": 1,
        },
    )
    assert moved.status_code == 200, moved.text
    return (
        wid,
        city_id,
        army_id,
        {
            "army_id": str(army_id),
            "x": point[0],
            "y": point[1],
            "kind": "mining",
            "name": "Coal Reach",
        },
    )


def send(operator, wid, body, key=None):
    response = command(operator, f"/{wid}/outposts/found", body, key)
    assert response.status_code == 200, response.text
    return UUID(response.json()["result"]["mission_id"])


def test_real_founding_reserves_crew_costs_once_and_produces_only_after_arrival() -> None:
    with player(admin=True) as operator, player(admin=True) as stranger:
        wid, city_id, army_id, body = prepared(operator)
        preview = operator.get(
            f"/api/v1/worlds/{wid}/outposts/founding-quote",
            params={k: v for k, v in body.items() if k != "name"},
        )
        assert preview.status_code == 200, preview.text
        quoted = preview.json()
        assert quoted["personnel"] == 4 and quoted["maximum_slots"] == 1
        with sessions() as db:
            population = db.get(City, city_id).population
        key = uuid4()
        mid = send(operator, wid, body, key)
        assert send(operator, wid, body, key) == mid
        assert command(stranger, f"/{wid}/outposts/found", body).status_code == 404
        assert command(operator, f"/{wid}/outposts/found", {**body, "cost": 0}).status_code == 422
        assert command(operator, f"/{wid}/outposts/found", body).status_code == 409
        with sessions() as db:
            mission = db.get(Mission, mid)
            plan = decode(mission)
            outward = mission.started_us + sum(plan.durations_us[: plan.turn_index])
            end = mission.started_us + plan.duration_us
            assert mission.personnel == 4 and mission.outpost_id is None
            assert (
                db.scalar(select(func.count()).select_from(Outpost).where(Outpost.world_id == wid))
                == 0
            )
            assert db.get(City, city_id).population == population
            world, city = db.get(World, wid), db.get(City, city_id)
            state = load_state(db, world, city, world_catalog(db, world))
            assert state.mobilized == 6  # Two real crawler crew plus four remote workers.
            assert city.workforce == population * 60 // 100 - 6
            costs = {
                r: quoted["cost"].get(r, 0)
                + quoted["kit_milli"].get(r, 0)
                + quoted["startup_milli"].get(r, 0)
                for r in state.stocks
            }
            reserved = list(
                db.scalars(
                    select(Ledger).where(
                        Ledger.correlation_id == mid,
                        Ledger.reason == "outpost_founding_reservation",
                    )
                )
            )
            assert {e.resource: -e.delta for e in reserved} == {r: a for r, a in costs.items() if a}
        advance_to(wid, outward)
        with sessions() as db:
            mission = db.get(Mission, mid)
            post = db.get(Outpost, mission.outpost_id)
            assert mission.outcome == "outpost_founded" and mission.personnel == 0
            assert post.crew == 4 and post.created_us == outward and post.name == body["name"]
            assert not mission.loot
            assert post.stocks["coal"] == quoted["startup_milli"]["coal"] * Q
            assert post.stocks["ore"] == 0
            assert db.get(Army, army_id).status == "deployed"
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(OutpostLedger)
                    .where(
                        OutpostLedger.outpost_id == post.id,
                        OutpostLedger.reason == "founding_supply",
                    )
                )
                == 2
            )
        advance_to(wid, end + 2 * 3_600_000_000)
        with sessions() as db:
            mission = db.get(Mission, mid)
            post = db.get(Outpost, mission.outpost_id)
            assert mission.status == "completed" and db.get(Army, army_id).status == "stationed"
            assert post.stocks["coal"] > quoted["startup_milli"]["coal"] * Q
            assert db.get(UnitStack, (wid, army_id, "supply_crawler")).count == 1
            world, city = db.get(World, wid), db.get(City, city_id)
            assert load_state(db, world, city, world_catalog(db, world)).mobilized == 6
        map_response = operator.get(
            f"/api/v1/worlds/{wid}/map",
            params={"x": body["x"], "y": body["y"], "width": 2, "height": 1},
        )
        assert map_response.status_code == 200, map_response.text
        observed = map_response.json()["tiles"]
        assert observed[1]["visibility"] == "visible"  # Remote lookout beyond the city radius.
        contact = observed[0]["intel"]["outpost"]
        assert contact["name"] == body["name"] and contact["kind"] == "mining"
        assert set(contact) == {"id", "name", "kind", "level", "owner"}
        assert set(contact["owner"]) == {"city_id", "name", "faction"}
        joined = command(
            stranger, f"/{wid}/join", {"faction": "black_oil", "city_name": "Distant Hearth"}
        )
        assert joined.status_code == 200, joined.text
        foreign = stranger.get(
            f"/api/v1/worlds/{wid}/map",
            params={"x": body["x"], "y": body["y"], "width": 2, "height": 1},
        )
        assert all(item["intel"] is None for item in foreign.json()["tiles"])


def test_recall_returns_the_actual_crew_and_reserved_kit_without_founding_or_loot_credit() -> None:
    with player(admin=True) as operator:
        wid, city_id, army_id, body = prepared(operator)
        mid = send(operator, wid, body)
        with sessions() as db:
            goods = deepcopy(db.get(Mission, mid).loot)
        recalled = command(operator, f"/{wid}/missions/{mid}/recall", {})
        assert recalled.status_code == 200, recalled.text
        with sessions() as db:
            first = db.get(Mission, mid).due_us
        advance_to(wid, first)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.personnel == 4 and mission.outcome == "recalled"
            home = mission.due_us + sum(decode(mission).durations_us[mission.step + 1 :])
        advance_to(wid, home)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status == "completed" and mission.personnel == 0
            assert mission.delivered == {r: a * Q for r, a in goods.items()}
            assert (
                db.scalar(select(func.count()).select_from(Outpost).where(Outpost.world_id == wid))
                == 0
            )
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(Ledger)
                    .where(Ledger.correlation_id == mid, Ledger.reason == "expedition_loot")
                )
                == 0
            )
            world, city = db.get(World, wid), db.get(City, city_id)
            assert load_state(db, world, city, world_catalog(db, world)).mobilized == 2


def test_concurrent_founders_share_one_actual_city_slot() -> None:
    with player(admin=True) as operator:
        wid, city_id, first_id, body = prepared(operator, recruits=2)
        made = command(operator, f"/{wid}/armies", {"name": "Second Carrier"})
        assert made.status_code == 200, made.text
        second_id = UUID(made.json()["result"]["army_id"])
        with sessions() as db:
            garrison = db.scalar(select(Army).where(Army.world_id == wid, Army.kind == "garrison"))
            garrison_id = garrison.id
        moved = command(
            operator,
            f"/{wid}/armies/transfer",
            {
                "source_id": str(garrison_id),
                "target_id": str(second_id),
                "unit": "supply_crawler",
                "count": 1,
            },
        )
        assert moved.status_code == 200, moved.text
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda bid: command(
                        operator, f"/{wid}/outposts/found", {**body, "army_id": str(bid)}
                    ),
                    (first_id, second_id),
                )
            )
        assert sorted(response.status_code for response in results) == [200, 409]
        with sessions() as db:
            missions = list(db.scalars(select(Mission).where(Mission.world_id == wid)))
            assert len(missions) == 1 and missions[0].personnel == 4
            assert (
                sum(
                    a.status == "deployed"
                    for a in db.scalars(select(Army).where(Army.world_id == wid))
                )
                == 1
            )


def test_escort_annihilation_loses_assigned_workers_and_cargo_exactly_once() -> None:
    with player(admin=True) as operator:
        wid, city_id, army_id, body = prepared(operator)
        mid = send(operator, wid, body)
        with sessions.begin() as db:
            mission = db.get(Mission, mid)
            population = db.get(City, city_id).population
            due = mission.due_us
            # Explicit shortage fixture exercises actual attrition, rather than assigning casualties.
            mission.supplies = {**mission.supplies, "food": 0}
            stock = stock_state(mission, decode(mission))
            stock.hungry_us = 3_600_000_000
            save_stock(mission, stock)
        advance_to(wid, due)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status == "completed" and mission.outcome == "destroyed"
            assert mission.personnel == 0 and mission.lost_personnel == 4
            assert db.get(City, city_id).population == population - 6
            assert not mission.loot and not mission.delivered
            assert db.get(UnitStack, (wid, army_id, "supply_crawler")).count == 0
            assert (
                db.scalar(select(func.count()).select_from(Outpost).where(Outpost.world_id == wid))
                == 0
            )
        process_world(wid)
        with sessions() as db:
            assert db.get(City, city_id).population == population - 6
            assert db.get(Mission, mid).lost_personnel == 4


def test_founding_crash_rolls_back_remote_stock_and_personnel_transfer(monkeypatch) -> None:
    import app.outposts.founding as founding

    with player(admin=True) as operator:
        wid, city_id, army_id, body = prepared(operator)
        mid = send(operator, wid, body)
        with sessions() as db:
            mission = db.get(Mission, mid)
            route = decode(mission)
            outward = mission.started_us + sum(route.durations_us[: route.turn_index])
        original = founding.arrive

        def crash(*args):
            original(*args)
            raise RuntimeError("crash after founding before commit")

        monkeypatch.setattr(founding, "arrive", crash)
        with pytest.raises(RuntimeError, match="before commit"):
            advance_to(wid, outward)
        with sessions() as db:
            assert db.get(Mission, mid).personnel == 4
            assert db.get(Mission, mid).outpost_id is None
            assert (
                db.scalar(select(func.count()).select_from(Outpost).where(Outpost.world_id == wid))
                == 0
            )
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(OutpostLedger)
                    .where(OutpostLedger.world_id == wid)
                )
                == 0
            )
        monkeypatch.setattr(founding, "arrive", original)
        advance_to(wid, outward)
        with sessions() as db:
            assert db.get(Mission, mid).personnel == 0
            assert db.get(Mission, mid).outcome == "outpost_founded"
            assert (
                db.scalar(select(func.count()).select_from(Outpost).where(Outpost.world_id == wid))
                == 1
            )
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(OutpostLedger)
                    .where(OutpostLedger.world_id == wid, OutpostLedger.reason == "founding_supply")
                )
                == 2
            )


def test_unknown_tile_and_insufficient_funds_do_not_deploy_or_reserve_crew() -> None:
    with player(admin=True) as operator:
        wid, city_id, army_id, body = prepared(operator)
        with sessions() as db:
            known = {
                (o.x, o.y)
                for o in db.scalars(select(Observation).where(Observation.world_id == wid))
            }
        unknown = next((x, y) for x in range(256) for y in range(256) if (x, y) not in known)
        response = command(
            operator, f"/{wid}/outposts/found", {**body, "x": unknown[0], "y": unknown[1]}
        )
        assert response.status_code == 404
        with sessions.begin() as db:
            db.get(Balance, (wid, city_id, "components")).amount = 0
        response = command(operator, f"/{wid}/outposts/found", body)
        assert response.status_code == 409, response.text
        with sessions() as db:
            assert db.get(Army, army_id).status == "stationed"
            assert (
                db.scalar(select(func.count()).select_from(Mission).where(Mission.world_id == wid))
                == 0
            )
            world, city = db.get(World, wid), db.get(City, city_id)
            assert load_state(db, world, city, world_catalog(db, world)).mobilized == 2


def test_stale_empty_intelligence_does_not_leak_hidden_claim_and_arrival_returns_materials() -> (
    None
):
    with player(admin=True) as operator, player(admin=True) as other:
        wid, city_id, army_id, body = prepared(operator)
        target = {**body, "kind": "military", "x": body["x"] + 2}
        scout = command(
            operator, f"/{wid}/missions/scout", {key: target[key] for key in ("army_id", "x", "y")}
        )
        assert scout.status_code == 200, scout.text
        scout_id = UUID(scout.json()["result"]["mission_id"])
        with sessions() as db:
            row = db.get(Mission, scout_id)
            home = row.started_us + decode(row).duration_us
        advance_to(wid, home)
        joined = command(
            other, f"/{wid}/join", {"faction": "black_oil", "city_name": "Other Hearth"}
        )
        assert joined.status_code == 200, joined.text
        other_city = UUID(joined.json()["result"]["city_id"])
        with sessions.begin() as db:
            owner = db.get(City, other_city)
            world = db.get(World, wid)
            x, y = target["x"], target["y"]
            # Fixture represents another already-arrived founder outside this city's vision.
            db.add(
                Outpost(
                    id=uuid4(),
                    world_id=wid,
                    city_id=other_city,
                    account_id=owner.account_id,
                    catalog_id=world.catalog_id,
                    name="Hidden competing post",
                    kind="military",
                    x=x,
                    y=y,
                    region=region((x, y)),
                    deposit=tile(world.seed, (x, y)).resource,
                    level=1,
                    crew=4,
                    created_us=home,
                    settled_us=home,
                    stocks={
                        r: 0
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
        preview = operator.get(
            f"/api/v1/worlds/{wid}/outposts/founding-quote",
            params={k: v for k, v in target.items() if k != "name"},
        )
        assert preview.status_code == 200, preview.text
        assert "Hidden competing" not in preview.text
        mid = send(operator, wid, target)
        with sessions() as db:
            row = db.get(Mission, mid)
            route = decode(row)
            end = row.started_us + route.duration_us
            goods = deepcopy(row.loot)
        advance_to(wid, end)
        with sessions() as db:
            row = db.get(Mission, mid)
            assert row.status == "completed" and row.outcome == "outpost_site_unavailable"
            assert row.outpost_id is None and row.personnel == 0
            assert row.delivered == {r: amount * Q for r, amount in goods.items()}
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(Outpost)
                    .where(Outpost.world_id == wid, Outpost.city_id == city_id)
                )
                == 0
            )


def test_two_real_accounts_race_for_one_site_and_loser_returns_crew_and_cargo():
    from unittest.mock import patch

    with player(admin=True) as first, player(admin=True) as second:
        # Real seed46 places the first two fair spawn slots20 tiles apart; no teleport fixture.
        with patch("app.worlds.service.secrets.randbits", return_value=46):
            wid, first_city, first_army, body = prepared(first)
        _, second_city, second_army, _ = prepared(second, world_id=wid)
        discovered = command(
            second,
            f"/{wid}/missions/scout",
            {"army_id": str(second_army), "x": body["x"], "y": body["y"]},
        )
        assert discovered.status_code == 200, discovered.text
        scout_id = UUID(discovered.json()["result"]["mission_id"])
        with sessions() as db:
            scout = db.get(Mission, scout_id)
            home = scout.started_us + decode(scout).duration_us
        advance_to(wid, home)
        competing = {**body, "army_id": str(second_army), "name": "Competing Coal Reach"}
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(send, first, wid, body), pool.submit(send, second, wid, competing)]
            mids = [job.result(timeout=30) for job in jobs]
        with sessions() as db:
            end = max(
                db.get(Mission, mid).started_us + decode(db.get(Mission, mid)).duration_us
                for mid in mids
            )
        advance_to(wid, end)
        with sessions() as db:
            missions = [db.get(Mission, mid) for mid in mids]
            assert sorted(m.outcome for m in missions) == [
                "outpost_founded",
                "outpost_site_unavailable",
            ]
            assert all(m.status == "completed" and m.personnel == 0 for m in missions)
            posts = list(db.scalars(select(Outpost).where(Outpost.world_id == wid)))
            assert len(posts) == 1 and posts[0].crew == 4
            loser = next(m for m in missions if m.outcome == "outpost_site_unavailable")
            goods = {
                r: loser.operation["kit"].get(r, 0) + loser.operation["startup"].get(r, 0)
                for r in set(loser.operation["kit"]) | set(loser.operation["startup"])
            }
            assert loser.delivered == {r: amount * Q for r, amount in goods.items() if amount}
            assert loser.lost_personnel == 0 and loser.outpost_id is None
            assert all(db.get(Army, aid).status == "stationed" for aid in (first_army, second_army))
            assert (
                db.get(City, first_city).population == db.get(City, second_city).population == 100
            )
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(Ledger)
                    .where(Ledger.world_id == wid, Ledger.reason == "admin_development_grant")
                )
                == 0
            )
        assert sorted(
            len(client.get(f"/api/v1/worlds/{wid}/outposts").json()["posts"])
            for client in (first, second)
        ) == [0, 1]
