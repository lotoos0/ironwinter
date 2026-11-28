from copy import deepcopy
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import Ledger
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.military.models import Army
from app.outposts.engine import advance, capacity
from app.outposts.models import Outpost, OutpostLedger
from app.outposts.persistence import load
from app.exploration.geography import spawn_slots, tile
from app.npc.models import Camp
from app.worlds.models import World, WorldClock
from app.npc.timeline import settle_events
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_expeditions import advance_to
from tests.test_outpost_founding import prepared, send


def established(operator, *, recruits=1, kind="mining", ruleset="outposts-1"):
    wid, city_id, army_id, body = prepared(operator, recruits=recruits, ruleset=ruleset)
    if kind != "mining":
        with sessions() as db:
            world = db.get(World, wid)
            catalog = world_catalog(db, world)
            definition = catalog.outposts.definitions[kind]
            occupied = set(spawn_slots(world.seed)) | {
                (c.x, c.y) for c in db.scalars(select(Camp).where(Camp.world_id == wid))
            }
            home = (body["x"] - 3, body["y"])
            # Select legitimate geography, then actually scout it with the trained carrier.
            points = sorted(
                ((x, y) for x in range(256) for y in range(256)),
                key=lambda p: (abs(p[0] - home[0]) + abs(p[1] - home[1]), p),
            )
            for point in points:
                terrain = tile(world.seed, point)
                if (
                    point not in occupied
                    and (not definition.deposits or terrain.resource in definition.deposits)
                    and (not definition.terrains or terrain.terrain in definition.terrains)
                ):
                    break
            else:
                raise AssertionError("No required outpost geography")
        body = {**body, "kind": kind, "x": point[0], "y": point[1], "name": kind + " station"}
        scout = command(
            operator, f"/{wid}/missions/scout", {k: body[k] for k in ("army_id", "x", "y")}
        )
        assert scout.status_code == 200, scout.text
        sid = UUID(scout.json()["result"]["mission_id"])
        with sessions() as db:
            route = db.get(Mission, sid)
            home_us = route.started_us + decode(route).duration_us
        advance_to(wid, home_us)
    mid = send(operator, wid, body)
    with sessions() as db:
        mission = db.get(Mission, mid)
        end = mission.started_us + decode(mission).duration_us
    advance_to(wid, end + 2 * 3_600_000_000)
    with sessions() as db:
        oid = db.get(Mission, mid).outpost_id
        assert oid is not None
    return wid, city_id, army_id, oid


def order(operator, wid, army, oid, operation, *, goods=None, target=None, key=None):
    body = {"army_id": str(army), "outpost_id": str(oid), "operation": operation}
    if goods is not None:
        body["goods"] = goods
    if target is not None:
        body["target_level"] = target
    response = command(operator, f"/{wid}/outposts/order", body, key)
    assert response.status_code == 200, response.text
    return UUID(response.json()["result"]["mission_id"])


def times(mid):
    with sessions() as db:
        mission = db.get(Mission, mid)
        route = decode(mission)
        return (
            mission.started_us + sum(route.durations_us[: route.turn_index]),
            mission.started_us + route.duration_us,
        )


def test_owner_views_are_pure_and_collection_is_physical_and_conserved() -> None:
    with player(admin=True) as operator, player(admin=True) as other:
        wid, city_id, army_id, oid = established(operator)
        with sessions() as db:
            post = db.get(Outpost, oid)
            before = (post.settled_us, deepcopy(post.stocks), deepcopy(post.budget))
            entries = db.scalar(
                select(func.count()).select_from(OutpostLedger).where(OutpostLedger.world_id == wid)
            )
        for _ in range(2):
            listing = operator.get(f"/api/v1/worlds/{wid}/outposts")
            assert listing.status_code == 200, listing.text
            own = listing.json()
            assert own["used_slots"] == own["maximum_slots"] == 1
            assert own["posts"][0]["collectable_milli"]["coal"] > 0
            assert own["posts"][0]["crew"] == 4
        with sessions() as db:
            post = db.get(Outpost, oid)
            assert (post.settled_us, post.stocks, post.budget) == before
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(OutpostLedger)
                    .where(OutpostLedger.world_id == wid)
                )
                == entries
            )
        assert (
            command(
                other, f"/{wid}/join", {"city_name": "Other Store Owner", "faction": "black_oil"}
            ).status_code
            == 200
        )
        assert other.get(f"/api/v1/worlds/{wid}/outposts").json()["posts"] == []
        denied = command(
            other,
            f"/{wid}/outposts/order",
            {"army_id": str(army_id), "outpost_id": str(oid), "operation": "collect"},
        )
        assert denied.status_code == 404
        preview = operator.get(
            f"/api/v1/worlds/{wid}/outposts/order-quote",
            params={"army_id": str(army_id), "outpost_id": str(oid), "operation": "collect"},
        )
        assert preview.status_code == 200, preview.text
        key = uuid4()
        mid = order(operator, wid, army_id, oid, "collect", key=key)
        assert order(operator, wid, army_id, oid, "collect", key=key) == mid
        arrival, home = times(mid)
        with sessions() as db:
            world = db.get(World, wid)
            catalog = world_catalog(db, world)
            projected = load(world, catalog, db.get(Outpost, oid))
            assert not advance(
                projected, catalog.outposts.definitions[projected.kind], 200, arrival
            )
        advance_to(wid, arrival)
        with sessions() as db:
            mission = db.get(Mission, mid)
            cargo = dict(mission.loot)
            assert cargo.get("coal", 0) > 0 and mission.outcome == "outpost_collected"
            assert (
                db.get(Outpost, oid).stocks["coal"] == projected.stocks["coal"] - cargo["coal"] * Q
            )
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(Ledger)
                    .where(Ledger.correlation_id == mid, Ledger.reason == "outpost_collection")
                )
                == 0
            )
            moved = list(
                db.scalars(select(OutpostLedger).where(OutpostLedger.correlation_id == mid))
            )
            assert {e.resource: -e.delta for e in moved} == cargo
        advance_to(wid, home)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status == "completed" and mission.cargo_reason == "outpost_collection"
            assert mission.delivered == {r: a * Q for r, a in cargo.items()}
            delivered = list(
                db.scalars(
                    select(Ledger).where(
                        Ledger.correlation_id == mid, Ledger.reason == "outpost_collection"
                    )
                )
            )
            assert {e.resource: e.delta for e in delivered} == cargo
        advance_to(wid, home)
        with sessions() as db:
            assert db.scalar(
                select(func.count())
                .select_from(Ledger)
                .where(Ledger.correlation_id == mid, Ledger.reason == "outpost_collection")
            ) == len(cargo)


def test_physical_supply_fills_only_available_space_and_returns_leftover() -> None:
    with player(admin=True) as operator:
        wid, city_id, army_id, oid = established(operator)
        with sessions.begin() as db:
            world = db.get(World, wid)
            post = db.get(Outpost, oid)
            catalog = world_catalog(db, world)
            maximum = capacity(load(world, catalog, post), catalog.outposts.definitions[post.kind])
            # Explicit saturation fixture, no production grant endpoint or city credit.
            post.stocks = {**post.stocks, "food": maximum - 10 * Q - 99}
            post.budget = {}
        goods = {"food": 1000, "coal": 2000}
        mid = order(operator, wid, army_id, oid, "supply", goods=goods)
        arrival, home = times(mid)
        with sessions() as db:
            world = db.get(World, wid)
            catalog = world_catalog(db, world)
            expected = load(world, catalog, db.get(Outpost, oid))
            advance(expected, catalog.outposts.definitions[expected.kind], 200, arrival)
        advance_to(wid, arrival)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.outcome == "outpost_supplied"
            leftover = dict(mission.loot)
            assert 0 < leftover["food"] < goods["food"]
            rows = list(
                db.scalars(select(OutpostLedger).where(OutpostLedger.correlation_id == mid))
            )
            accepted = {e.resource: e.delta for e in rows}
            for resource, amount in goods.items():
                assert accepted.get(resource, 0) + leftover.get(resource, 0) == amount
                assert (
                    db.get(Outpost, oid).stocks[resource]
                    == expected.stocks[resource] + accepted.get(resource, 0) * Q
                )
        advance_to(wid, home)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.delivered == {r: a * Q for r, a in leftover.items()}
            assert mission.cargo_reason == "mission_cargo_return"


def test_parallel_delivered_upgrades_consume_one_kit_and_return_the_stale_one() -> None:
    with player(admin=True) as operator:
        wid, city_id, first_army, oid = established(operator, recruits=2)
        made = command(operator, f"/{wid}/armies", {"name": "Second Upgrade Carrier"})
        assert made.status_code == 200
        second_army = UUID(made.json()["result"]["army_id"])
        with sessions() as db:
            garrison = db.scalar(select(Army).where(Army.world_id == wid, Army.kind == "garrison"))
            garrison_id = garrison.id
        transfer = command(
            operator,
            f"/{wid}/armies/transfer",
            {
                "source_id": str(garrison_id),
                "target_id": str(second_army),
                "unit": "supply_crawler",
                "count": 1,
            },
        )
        assert transfer.status_code == 200, transfer.text
        first = order(operator, wid, first_army, oid, "upgrade", target=2)
        second = order(operator, wid, second_army, oid, "upgrade", target=2)
        home = max(times(first)[1], times(second)[1])
        with sessions() as db:
            assert db.get(Outpost, oid).level == 1
        advance_to(wid, home)
        with sessions() as db:
            missions = [db.get(Mission, mid) for mid in (first, second)]
            assert sorted(m.outcome for m in missions) == [
                "outpost_upgrade_cancelled",
                "outpost_upgraded",
            ]
            assert db.get(Outpost, oid).level == 2 and db.get(Outpost, oid).crew == 4
            stale = next(m for m in missions if m.outcome == "outpost_upgrade_cancelled")
            winner = next(m for m in missions if m.outcome == "outpost_upgraded")
            assert stale.delivered == {"steel": 46500 * Q, "components": 12400 * Q}
            assert not winner.delivered


def test_recalled_supply_keeps_cargo_until_actual_return() -> None:
    with player(admin=True) as operator:
        wid, city_id, army_id, oid = established(operator)
        mid = order(operator, wid, army_id, oid, "supply", goods={"food": 5000})
        response = command(operator, f"/{wid}/missions/{mid}/recall", {})
        assert response.status_code == 200, response.text
        with sessions() as db:
            first = db.get(Mission, mid).due_us
        advance_to(wid, first)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.outcome == "recalled" and mission.loot == {"food": 5000}
            home = mission.due_us + sum(decode(mission).durations_us[mission.step + 1 :])
        advance_to(wid, home)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status == "completed" and mission.delivered == {"food": 5000 * Q}
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(OutpostLedger)
                    .where(OutpostLedger.correlation_id == mid)
                )
                == 0
            )


def test_collection_crash_rolls_back_remote_debit_and_retry_loads_once(monkeypatch) -> None:
    import app.outposts.transfers as transfers

    with player(admin=True) as operator:
        wid, city_id, army_id, oid = established(operator)
        mid = order(operator, wid, army_id, oid, "collect")
        arrival, home = times(mid)
        with sessions() as db:
            before = deepcopy(db.get(Outpost, oid).stocks)
        original = transfers.arrive

        def crash(*args):
            original(*args)
            raise RuntimeError("crash before collection commit")

        monkeypatch.setattr(transfers, "arrive", crash)
        with pytest.raises(RuntimeError, match="before collection"):
            advance_to(wid, arrival)
        with sessions() as db:
            assert db.get(Outpost, oid).stocks == before
            assert not db.get(Mission, mid).loot
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(OutpostLedger)
                    .where(OutpostLedger.correlation_id == mid)
                )
                == 0
            )
        monkeypatch.setattr(transfers, "arrive", original)
        advance_to(wid, home)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status == "completed" and mission.delivered.get("coal", 0) > 0
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(OutpostLedger)
                    .where(OutpostLedger.correlation_id == mid)
                )
                == 1
            )


def test_remote_catchup_is_committable_but_cannot_skip_or_repeat_supply_arrival() -> None:
    with player(admin=True) as operator:
        wid, city_id, army_id, oid = established(operator)
        with sessions.begin() as db:
            clock = db.get(WorldClock, wid)
            clock.game_us += 4 * 3_600_000_000
            target = clock.game_us
        # Catch up shared camps only; leave the real remote economy deliberately behind.
        for _ in range(8):
            with sessions.begin() as db:
                world = db.scalar(select(World).where(World.id == wid).with_for_update())
                if not settle_events(db, world, world_catalog(db, world), target):
                    break
        mid = order(operator, wid, army_id, oid, "supply", goods={"food": 5000})
        arrival, _ = times(mid)
        with sessions.begin() as db:
            db.get(WorldClock, wid).game_us = arrival
            world = db.get(World, wid)
            catalog = world_catalog(db, world)
            expected = load(world, catalog, db.get(Outpost, oid))
            advance(expected, catalog.outposts.definitions[expected.kind], 200, arrival)
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            assert settle_events(db, world, world_catalog(db, world), arrival, max_segments=1)
            mission = db.get(Mission, mid)
            assert mission.step == decode(mission).turn_index - 1
            assert mission.loot == {"food": 5000}
            assert db.get(Outpost, oid).settled_us < arrival
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(OutpostLedger)
                    .where(OutpostLedger.correlation_id == mid)
                )
                == 0
            )
        listing = operator.get(f"/api/v1/worlds/{wid}/outposts").json()
        assert listing["posts"][0]["catching_up"]
        assert listing["posts"][0]["observed_us"] < arrival
        for _ in range(8):
            with sessions.begin() as db:
                world = db.scalar(select(World).where(World.id == wid).with_for_update())
                if not settle_events(db, world, world_catalog(db, world), arrival, max_segments=1):
                    break
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.outcome == "outpost_supplied" and not mission.loot
            assert db.get(Outpost, oid).stocks["food"] == expected.stocks["food"] + 5000 * Q
            assert (
                db.scalar(
                    select(func.sum(OutpostLedger.delta)).where(
                        OutpostLedger.correlation_id == mid, OutpostLedger.resource == "food"
                    )
                )
                == 5000
            )


@pytest.mark.parametrize(
    "body",
    [
        {"operation": "supply", "goods": {"coal": -1}},
        {"operation": "supply", "goods": {"coal": True}},
        {"operation": "supply", "goods": {"secret": 1}},
        {"operation": "collect", "goods": {"steel": 1}},
        {"operation": "upgrade"},
    ],
)
def test_invalid_remote_order_is_not_a_cargo_or_upgrade_bypass(body) -> None:
    from app.outposts.schemas import OutpostOrder

    with pytest.raises(ValueError):
        OutpostOrder.model_validate({"army_id": uuid4(), "outpost_id": uuid4(), **body})


@pytest.mark.parametrize("kind", ["mining", "oil", "military", "logistics", "research", "thermal"])
def test_each_authored_type_supports_real_found_supply_collect_and_upgrade(kind) -> None:
    with player(admin=True) as operator:
        wid, city_id, army_id, oid = established(operator, kind=kind)
        listing = operator.get(f"/api/v1/worlds/{wid}/outposts").json()["posts"][0]
        assert listing["kind"] == kind
        goods = {r: 5000 for r in listing["supply_resources"]}
        supply_id = order(operator, wid, army_id, oid, "supply", goods=goods)
        advance_to(wid, times(supply_id)[1])
        with sessions() as db:
            assert db.get(Mission, supply_id).outcome == "outpost_supplied"
        claim_id = order(operator, wid, army_id, oid, "collect")
        advance_to(wid, times(claim_id)[1])
        with sessions() as db:
            mission = db.get(Mission, claim_id)
            post = db.get(Outpost, oid)
            catalog = world_catalog(db, db.get(World, wid))
            assert mission.outcome == "outpost_collected" and any(mission.delivered.values())
            expected = (
                {post.deposit}
                if kind == "mining"
                else set(catalog.outposts.definitions[kind].outputs_per_hour)
            )
            assert set(mission.delivered) <= expected
            assert post.crew == 4
        upgrade_id = order(operator, wid, army_id, oid, "upgrade", target=2)
        advance_to(wid, times(upgrade_id)[1])
        with sessions() as db:
            assert db.get(Mission, upgrade_id).outcome == "outpost_upgraded"
            assert db.get(Outpost, oid).level == 2
