"""Opt-in capacity probe. Run against a disposable migrated TestDB."""
import json
import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from math import ceil
from threading import Barrier, Event
from time import perf_counter
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from httpx import Client
from sqlalchemy import func, select, text
from websockets.sync.client import ClientConnection, connect

from app.cities.models import Ledger
from app.database import engine, sessions
from app.market.models import MarketOrder
from app.npc.timeline import next_event
from app.simulation.models import Job
from app.worker import process_world, publish_outbox
from app.worker_health import event_lag
from app.worlds.models import Membership, World, WorldClock
from tests.capacity_combat import prepare_encounter, verify_encounter
from tests.test_city import admin_command, authenticate_player, command, player
from tests.test_market_api import (
    convoy_home_time, dispatch_paid_convoy, prepare_paid_convoy, prepare_traders,
    tick as advance_setup, verify_convoy_return, view,
)
from tests.test_market_dispatch import dispatch_race

MEMBERS = 500
CONCURRENT = int(os.getenv("IRONWINTER_CAPACITY_CLIENTS", "20"))
ROUNDS = 75
NETWORK_ORIGIN = "http://web:8080"


def percentile(values: list[float], fraction: float) -> float:
    return sorted(values)[ceil(len(values) * fraction) - 1]


def chat_reader(client: Client, wid: UUID, socket: ClientConnection,
                sent: dict[tuple[UUID, int], float]) -> dict[str, list[float]]:
    timings: dict[str, list[float]] = {"chat notification": [], "chat visible": []}
    expected: set[str] = set()
    for sequence in range(1, 9):
        deadline = perf_counter() + 35
        while True:
            frame = json.loads(socket.recv(timeout=max(0, deadline - perf_counter())))
            if frame == {"type": "sync", "sequence": sequence}:
                break
            assert frame == {"type": "heartbeat", "sequence": sequence - 1}
        start = sent[wid, sequence]
        timings["chat notification"].append((perf_counter() - start) * 1000)
        history = client.get(f"/api/v1/worlds/{wid}/chat?channel=global")
        timings["chat visible"].append((perf_counter() - start) * 1000)
        assert history.status_code == 200, history.text
        expected.add(f"Trade {wid} round {sequence}")
        entries = history.json()
        assert len(entries) == sequence and {entry["body"] for entry in entries} == expected
    return timings


def send_chat(wid, seller, sent, sequence, timings):
    sent[wid, sequence] = perf_counter()
    message = command(seller, f"/{wid}/chat", {"channel": "global", "body": f"Trade {wid} round {sequence}"})
    assert message.status_code == 200, message.text
    timings.setdefault("POST chat", []).append((perf_counter() - sent[wid, sequence]) * 1000)


def combat_cycles(wid, seller, buyer, rival, scenario, started, stopped, sent):
    timings = {}
    for sequence, offset in enumerate(range(5, 120, 15), 1):
        if stopped.wait(max(0, started + offset - perf_counter())):
            break
        send_chat(wid, seller, sent, sequence, timings)
        if sequence == 5:
            timings.update(verify_encounter(wid, seller, buyer, rival, scenario))
    return timings


def trade_cycles(wid: UUID, seller: Client, buyer: Client, started: float, stopped: Event,
                 sent: dict[tuple[UUID, int], float] | None,
                 delivery: tuple[UUID, int] | None, home_time: int | None,
                 race: tuple[dict[str, str], Barrier] | None) -> dict[str, list[float]]:
    timings: dict[str, list[float]] = {}

    def submit(client, action, body, key=None, *, replay=False):
        tick = perf_counter()
        response = command(client, f"/{wid}/market/{action}", body, key)
        label = "buy replay" if replay else action
        timings.setdefault("POST market " + label, []).append((perf_counter() - tick) * 1000)
        assert response.status_code == 200, response.text
        return response.json()["result"]

    for sequence, offset in enumerate(range(5, 120, 15), 1):
        if stopped.wait(max(0, started + offset - perf_counter())):
            break
        if race and sequence == 3:
            timings.update(dispatch_race(wid, seller, buyer, *race))
        if delivery and sequence in (1, 5):
            tid, arrival = delivery
            shipment = next(row for row in view(buyer, wid)["orders"] if row["id"] == str(tid))
            if sequence == 1 and home_time is None:
                assert shipment["phase"] == "transit"
            else:
                assert shipment["phase"] == "settled" and shipment["settled_us"] == arrival
                assert shipment["delivered_milli"] == 10000
                if home_time is not None:
                    verify_convoy_return(wid, tid, arrival, home_time, completed=sequence == 5)
                claim = {"order_id": str(tid)}
                if home_time is None or sequence == 1:
                    assert submit(seller, "orders/claim", claim)["claimed_milli"] == 7500
                assert submit(seller, "orders/claim", claim)["claimed_milli"] == 0
        offer = submit(seller, "offers", {"resource": "steel", "quantity_milli": 10000, "unit_price_milli": 750})
        body = {"offer_id": offer["offer_id"], "quantity_milli": 4000}
        key = uuid4()
        order = submit(buyer, "buy", body, key)
        assert order["payment_milli"] == 3000
        if sent is not None:
            send_chat(wid, seller, sent, sequence, timings)
        assert submit(buyer, "buy", body, key, replay=True) == order
        target = {"order_id": order["order_id"]}
        submit(buyer, "orders/cancel", target)
        assert submit(buyer, "orders/claim", target)["claimed_milli"] == 3000
        assert submit(seller, "offers/close", {"offer_id": offer["offer_id"]})["withdrawn_milli"] == 10000
    return timings


@pytest.mark.skipif(os.getenv("IRONWINTER_CAPACITY_PROBE") != "1", reason="opt-in capacity measurement")
def test_capacity() -> None:
    assert engine.url.database == "ironwinter_capacity"
    network = os.getenv("IRONWINTER_CAPACITY_NETWORK") == "1"
    world_count = int(os.getenv("IRONWINTER_CAPACITY_WORLDS", "1"))
    assert CONCURRENT in (20, 50, 100)
    assert world_count in (1, 2, 4, 5, 10, 20) and CONCURRENT % world_count == 0
    mixed = os.getenv("IRONWINTER_CAPACITY_MIXED") == "1"
    market = os.getenv("IRONWINTER_CAPACITY_MARKET") == "1"
    trade = os.getenv("IRONWINTER_CAPACITY_TRADE") == "1"
    live = os.getenv("IRONWINTER_CAPACITY_CHAT") == "1"
    convoy = os.getenv("IRONWINTER_CAPACITY_CONVOY") == "1"
    returning = os.getenv("IRONWINTER_CAPACITY_RETURN") == "1"
    dispatch = os.getenv("IRONWINTER_CAPACITY_DISPATCH") == "1"
    combat = os.getenv("IRONWINTER_CAPACITY_COMBAT") == "1"
    assert not combat or (live and not convoy and CONCURRENT > 3 * world_count)
    assert not dispatch or (convoy and not returning)
    assert not returning or convoy
    assert not convoy or live
    assert not live or trade
    if trade:
        assert network and mixed and market and CONCURRENT > 2 * world_count
    builders = CONCURRENT - ((3 if combat else 2) * world_count if trade else 0)

    @contextmanager
    def account(*, admin: bool = False) -> Iterator[Client]:
        if network:
            with Client(base_url=NETWORK_ORIGIN, headers={"origin": NETWORK_ORIGIN},
                        timeout=15, trust_env=False) as citizen:
                authenticate_player(citizen, admin=admin)
                yield citizen
        else:
            with player(admin=admin) as citizen:
                yield citizen

    world_ids = []
    with ExitStack() as creation:
        if live:
            # Only world creation uses the unselectable test catalog locally.
            from tests.test_alliance_service import alliance_catalog
            operator = creation.enter_context(player(admin=True))
            creation.enter_context(alliance_catalog())
            if convoy or combat:
                creation.enter_context(patch("app.worlds.service.secrets.randbits", return_value=9157 if combat else 46))
        else:
            operator = creation.enter_context(account(admin=True))
        for index in range(world_count):
            response = admin_command(operator, "/worlds", {
                "name": f"Capacity probe {index + 1}", "mode": "public", "speed": 1,
                "ruleset": "interception-1", "reason": "Isolated capacity measurement",
            })
            assert response.status_code == 201, response.text
            world_ids.append(UUID(response.json()["world_id"]))

    def join(index: int) -> None:
        world_id = world_ids[index % world_count]
        with account() as citizen:
            response = command(citizen, f"/{world_id}/join", {
                "city_name": f"Capacity City {index}", "faction": "foundry",
            })
            assert response.status_code == 200, response.text

    started = perf_counter()
    # Password hashing during setup is outside the measured workload.
    with ExitStack() as stack:
        traders = []
        encounters = []
        deliveries: dict[UUID, tuple[UUID, int]] = {}
        home_times: dict[UUID, int] = {}
        provisions: dict[UUID, dict[str, int]] = {}
        races: dict[UUID, tuple[dict[str, str], Barrier]] = {}
        if dispatch:
            barrier = Barrier(world_count * 4)
        if combat:
            with ThreadPoolExecutor(max_workers=3) as setup:
                for wid in world_ids:
                    party = [stack.enter_context(account()) for _ in range(3)]
                    encounters.append((wid, *party, setup.submit(prepare_encounter, wid, *party)))
                for *_, future in encounters:
                    future.result()
        elif trade:
            for wid in world_ids:
                seller, buyer = stack.enter_context(account()), stack.enter_context(account())
                prepare_traders(wid, seller, buyer)
                if dispatch:
                    params, costs = prepare_paid_convoy(wid, seller, buyer)
                    races[wid] = params, barrier
                    provisions[wid] = {r: amount for r, amount in costs.items() if amount}
                    assert set(provisions[wid]) == {"food", "fuel"}
                elif convoy:
                    tid, arrival, costs = dispatch_paid_convoy(wid, seller, buyer)
                    provisions[wid] = {r: amount for r, amount in costs.items() if amount}
                    assert set(provisions[wid]) == {"food", "fuel"}
                    with sessions() as db:
                        if returning:
                            home_times[wid] = convoy_home_time(db, wid, tid)
                        remaining = home_times.get(wid, arrival) - db.get_one(WorldClock, wid).game_us
                    assert remaining > 45_000_000
                    advance_setup(wid, remaining // 1_000_000 - 45)
                    for _ in range(32):
                        with sessions() as db:
                            world = db.get_one(World, wid, with_for_update=True)
                            due = next_event(db, world)
                            if due is None or due.due_us > db.get_one(WorldClock, wid).game_us:
                                break
                        process_world(wid, wait_for_lock=True)
                    else:
                        pytest.fail("Convoy setup did not drain due world events")
                    deliveries[wid] = tid, arrival
                traders.append((wid, seller, buyer))
        with ThreadPoolExecutor(max_workers=4) as setup:
            list(setup.map(join, range(MEMBERS - CONCURRENT)))
        citizens: list[tuple[Client, UUID]] = []
        builder_ids: list[UUID] = []
        for index in range(MEMBERS - builders, MEMBERS):
            world_id = world_ids[index % world_count]
            citizen = stack.enter_context(account())
            response = command(citizen, f"/{world_id}/join", {
                "city_name": f"Capacity City {index}", "faction": "foundry",
            })
            assert response.status_code == 200, response.text
            citizens.append((citizen, world_id))
            builder_ids.append(UUID(response.json()["result"]["city_id"]))
        with sessions() as db:
            for world_id in world_ids:
                assert db.scalar(select(func.count()).select_from(Membership).where(
                    Membership.world_id == world_id)) == MEMBERS // world_count
        if trade:
            with sessions.begin() as db:
                for wid in world_ids:
                    db.get_one(World, wid, with_for_update=True)
                    clock = db.get_one(WorldClock, wid)
                    clock.wall_anchor, clock.paused = datetime.now(UTC), False
        print(f"Setup: {MEMBERS} memberships across {world_count} worlds in {perf_counter() - started:.1f}s", flush=True)

        stopped = Event()
        worker_samples: list[float] = []
        lag_samples: dict[UUID, list[int]] = {world_id: [] for world_id in world_ids}
        lock_samples: list[int] = []
        connection_samples: list[int] = []

        def monitor() -> None:
            while not stopped.is_set():
                with sessions() as db:
                    connection_samples.append(db.execute(text("""
                        SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()
                    """)).scalar_one())
                    for world_id in world_ids:
                        lag_samples[world_id].append(event_lag(db, db.get_one(World, world_id)).lag_us)
                    lock_samples.append(db.execute(text("""
                        SELECT count(*) FROM pg_stat_activity
                        WHERE datname = current_database() AND wait_event_type = 'Lock'
                    """)).scalar_one())
                if not network:
                    tick = perf_counter()
                    for world_id in world_ids:
                        process_world(world_id)
                        assert publish_outbox(world_id)
                    worker_samples.append((perf_counter() - tick) * 1000)
                stopped.wait(0.5)

        def traffic(participant: tuple[Client, UUID]) -> dict[str, list[float]]:
            citizen, world_id = participant
            prefix = f"/api/v1/worlds/{world_id}"
            paths = ["/city", "/city/ledger"]
            if mixed:
                paths.append("/map")
            if market:
                paths.append("/market")
            timings: dict[str, list[float]] = {path: [] for path in paths}
            timings["round start delay"] = []
            tick = perf_counter()
            response = command(citizen, f"/{world_id}/city/construction", {"plot": 2, "building": "coal_mine"})
            timings["POST construction"] = [(perf_counter() - tick) * 1000]
            assert response.status_code == 200, response.text
            if network:
                phases = dict(part.strip().split(";dur=") for part in response.headers["Server-Timing"].split(","))
                assert phases.keys() == {"world", "build", "receipt"}
                for phase, value in phases.items():
                    timings[f"construction {phase}"] = [float(value)]
                measured = sum(map(float, phases.values()))
                timings["construction outside phases"] = [timings["POST construction"][0] - measured]
            start = perf_counter()
            for round_number in range(120 if trade else ROUNDS):
                scheduled = start + round_number
                stopped.wait(max(0, scheduled - perf_counter()))
                timings["round start delay"].append(max(0, perf_counter() - scheduled) * 1000)
                for suffix in paths:
                    if suffix == "/map" and round_number % 5:
                        continue
                    if suffix == "/market" and round_number % 10 != 3:
                        continue
                    tick = perf_counter()
                    response = citizen.get(prefix + suffix)
                    timings[suffix].append((perf_counter() - tick) * 1000)
                    assert response.status_code == 200, response.text
            return timings

        listeners = []
        sent: dict[tuple[UUID, int], float] = {}
        if live:
            for citizen, wid in citizens:
                socket = stack.enter_context(connect(
                    f"ws://web:8080/api/v1/worlds/{wid}/chat/live?channel=global",
                    origin=NETWORK_ORIGIN, proxy=None,
                    additional_headers={"Cookie": "iw_session=" + citizen.cookies["iw_session"]}))
                assert json.loads(socket.recv(timeout=10)) == {"type": "sync", "sequence": 0}
                listeners.append((citizen, wid, socket))
        started = perf_counter()
        print(f"Workload started at {datetime.now(UTC).isoformat()} for worlds {world_ids}", flush=True)
        with ThreadPoolExecutor(max_workers=CONCURRENT + 1 + len(listeners)) as pool:
            background = pool.submit(monitor)
            readers = [pool.submit(chat_reader, *listener, sent) for listener in listeners]
            contracts = [pool.submit(trade_cycles, *pair, started, stopped, sent if live else None,
                                     deliveries.get(pair[0]), home_times.get(pair[0]), races.get(pair[0]))
                         for pair in traders]
            contracts.extend(pool.submit(combat_cycles, *party, future.result(), started, stopped, sent)
                             for *party, future in encounters)
            try:
                samples = list(pool.map(traffic, citizens))
                samples.extend(task.result() for task in contracts)
                samples.extend(task.result() for task in readers)
            finally:
                stopped.set()
            background.result()
        with sessions() as db:
            completed = dict(db.execute(select(Job.world_id, func.count()).where(
                Job.world_id.in_(world_ids), Job.building == "coal_mine",
                Job.city_id.in_(builder_ids),
                Job.status == "completed").group_by(Job.world_id)).all())
            for wid, _, _ in traders:
                count = 9 if convoy else 8
                assert db.scalar(select(func.count()).select_from(MarketOrder).where(MarketOrder.world_id == wid)) == count
                entries = select(Ledger.city_id, Ledger.resource, func.count(), func.sum(Ledger.delta),
                                 func.sum(-Ledger.delta).filter(Ledger.delta < 0)).where(
                    Ledger.world_id == wid, Ledger.reason.like("market_%")).group_by(Ledger.city_id, Ledger.resource)
                rows = db.execute(entries).all()
                assert len({row[0] for row in rows}) == 2
                if convoy:
                    tid = UUID(races[wid][0]["order_id"]) if dispatch else deliveries[wid][0]
                    order = db.get_one(MarketOrder, tid)
                    assert order.world_id == wid
                    expected = {
                        (order.seller_city_id, "steel"): (17, -10000, 90000),
                        (order.buyer_city_id, "credits"): (17, -7500, 31500),
                        **{(order.seller_city_id, r): (1, -amount, amount)
                           for r, amount in provisions[wid].items()},
                    }
                    if dispatch:
                        assert order.phase == "transit"
                    else:
                        expected[order.seller_city_id, "credits"] = (1, 7500, None)
                        expected[order.buyer_city_id, "steel"] = (1, 10000, None)
                    assert {(cid, resource): (n, net, reserved) for cid, resource, n, net, reserved in rows} == expected
                else:
                    assert sorted(tuple(row[1:]) for row in rows) == [
                        ("credits", 16, 0, 24000), ("steel", 16, 0, 80000)]
                assert db.scalar(select(func.count()).select_from(Ledger).where(
                    Ledger.world_id == wid, Ledger.reason == "market_payment_reserved")) == count

        print(f"Workload: {CONCURRENT} clients, {perf_counter() - started:.1f}s, {sum(completed.values())} completed builds")
        print(f"Workload finished at {datetime.now(UTC).isoformat()}")
        measurements: dict[str, list[float]] = {}
        for sample in samples:
            for path, durations in sample.items():
                measurements.setdefault(path, []).extend(durations)
        if worker_samples:
            measurements["worker tick"] = worker_samples
        for label, values in measurements.items():
            print(f"{label}: n={len(values)}, p95={percentile(values, 0.95):.1f}ms, "
                  f"p99={percentile(values, 0.99):.1f}ms, max={max(values):.1f}ms")
        for world_id, delays in lag_samples.items():
            print(f"World {world_id}: completed={completed.get(world_id, 0)}, "
                  f"lag samples={len(delays)}, max lag={max(delays) / 1e6:.3f}s")
        print(f"DB lock samples: max={max(lock_samples)}, positive={sum(value > 0 for value in lock_samples)}")
        print(f"DB connections: sampled peak={max(connection_samples)}")
        assert completed == dict.fromkeys(world_ids, builders // world_count)
