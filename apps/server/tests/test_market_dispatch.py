"""Concurrent physical shipment dispatch through authenticated HTTP."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import perf_counter
from uuid import UUID, uuid4

from httpx import Client
from sqlalchemy import select

from app.cities.models import Ledger
from app.database import sessions
from app.exploration.missions import Mission
from app.market.models import MarketOrder
from app.military.models import Army
from app.simulation.models import Receipt
from tests.test_city import command, player
from tests.test_market_api import prepare_paid_convoy, setup, view


def dispatch_race(wid: UUID, seller: Client, buyer: Client, params: dict[str, str],
                  barrier: Barrier) -> dict[str, list[float]]:
    keys = (uuid4(), uuid4())

    def send(key: UUID):
        barrier.wait(timeout=15)
        start = perf_counter()
        response = command(seller, f"/{wid}/market/dispatch", params, key)
        return response, (perf_counter() - start) * 1000

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(send, keys * 2))
    timings: dict[str, list[float]] = {}
    with sessions() as db:
        order = db.get_one(MarketOrder, UUID(params["order_id"]))
        assert order.world_id == wid and order.phase == "transit"
        mission, = db.scalars(select(Mission).where(Mission.world_id == wid, Mission.kind == "market_delivery"))
        assert mission.id == order.mission_id and mission.army_id == UUID(params["army_id"])
        assert mission.loot == {"steel": 10000} and mission.status == "outbound"
        assert db.get_one(Army, mission.army_id).status == "deployed"
        for i, key in enumerate(keys):
            first, retry = results[i], results[i + 2]
            assert first[0].status_code == retry[0].status_code and first[0].json() == retry[0].json()
            receipt = db.get(Receipt, (order.seller_account_id, key))
            if first[0].status_code == 200:
                assert receipt is not None and receipt.response == first[0].json()
                assert receipt.response["result"]["mission_id"] == str(mission.id)
                label = "dispatch accepted or replayed"
            else:
                assert first[0].status_code == 409 and first[0].json()["detail"] == "market_order_not_dispatchable"
                assert receipt is None
                label = "dispatch rejected"
            assert label not in timings
            timings[label] = [first[1], retry[1]]
    row = next(item for item in view(buyer, wid)["orders"] if item["id"] == params["order_id"])
    assert row["phase"] == "transit" and row["mission_id"] is None
    return timings


def test_competing_dispatch_and_retries_reserve_provisions_once():
    with player(admin=True) as operator, player() as seller, player() as buyer:
        wid = setup(operator, seller, buyer)
        params, costs = prepare_paid_convoy(wid, seller, buyer)
        dispatch_race(wid, seller, buyer, params, Barrier(4))
        with sessions() as db:
            order = db.get_one(MarketOrder, UUID(params["order_id"]))
            charges = db.execute(select(Ledger.resource, Ledger.delta).where(
                Ledger.world_id == wid, Ledger.city_id == order.seller_city_id,
                Ledger.correlation_id == order.mission_id, Ledger.reason == "market_convoy_supplies"))
            assert sorted(charges) == sorted((resource, -amount) for resource, amount in costs.items() if amount)
