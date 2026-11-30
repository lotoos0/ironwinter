"""Physical application/worker integration, before public Market API activation."""
import subprocess
import sys
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.cities.models import Balance, City, Ledger
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import settle_economy_timeline
from app.economy.models import EconomyCheckpoint
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import save_stock, stock_state
from app.exploration.missions import Mission
from app.market import persistence, shipments
from app.market.models import MarketOrder
from app.military.models import Army, UnitLedger
from app.npc.timeline import settle_events
from app.weather.engine import HOUR_US
from app.worlds.models import WorldClock
from app.worlds.service import execute_command, visible_world
from app.worker import process_world
from tests.test_city import admin_command, command, player
from tests.test_m4_progression import advance
from tests.test_market_persistence import context
from tests.test_outpost_founding import prepared


def setup(seller, buyer):
    with patch('app.worlds.service.secrets.randbits', return_value=46):
        wid, sid, aid, _ = prepared(seller, ruleset='civic-progression-1')
    reply = command(buyer, f'/{wid}/join', {'city_name': 'Convoy Receiver', 'faction': 'iron_rail'})
    assert reply.status_code == 200, reply.text
    with sessions.begin() as db:
        world, sender, catalog = context(db, wid, sid)
        receiver = db.scalar(select(City).where(City.world_id == wid, City.name == 'Convoy Receiver'))
        at_us = db.get(WorldClock, wid).game_us
        for city in [sender, receiver]:
            state, trace = settle_economy_timeline(db, world, city, catalog, at_us)
            assert state.time_us == at_us and not trace.pending_events
        offer = persistence.create_offer(db, world, sender, catalog, uuid4(), 'steel', 10000, 750, at_us)
        order = persistence.reserve_order(db, world, receiver, catalog, offer, uuid4(), 10000, at_us)
        return wid, sid, receiver.id, aid, order.id


def send(wid, sid, aid, tid, *, owner=None, key=None):
    key = key or uuid4()
    body = shipments.DispatchTrade(order_id=tid, army_id=aid)
    with sessions() as db:
        account_id = owner or db.get(City, sid).account_id
        result = execute_command(db, account_id, key, ['market-dispatch', str(wid), body.model_dump(mode='json')],
            lambda: shipments.dispatch(db, visible_world(db, wid, account_id, lock=True), account_id, key, body))
        return UUID(result.result['mission_id'])


def forward(operator, wid, target_us):
    with sessions() as db:
        current = db.get(WorldClock, wid).game_us
    if target_us > current:
        advance(operator, wid, (target_us - current + 999999) // 1000000)
    else:
        process_world(wid)


def travel_times(mid):
    with sessions() as db:
        mission = db.get(Mission, mid)
        plan = decode(mission)
        return (mission.started_us + sum(plan.durations_us[:plan.turn_index]),
                (mission.recalled_us or mission.started_us) + plan.duration_us)


def test_actual_paid_goods_wait_for_receiver_arrival_and_command_retry_dispatches_once():
    with player(admin=True) as seller, player(admin=True) as buyer:
        wid, sid, bid, aid, tid = setup(seller, buyer)
        with sessions() as db:
            buyer_id = db.get(City, bid).account_id
        with pytest.raises(HTTPException) as denied:
            send(wid, sid, aid, tid, owner=buyer_id)
        assert denied.value.status_code == 404
        key = uuid4()
        mid = send(wid, sid, aid, tid, key=key)
        assert send(wid, sid, aid, tid, key=key) == mid
        with sessions() as db:
            assert db.get(Balance, (wid, bid, 'steel')).amount == 3000000
            assert db.get(Mission, mid).loot == {'steel': 10000}
            assert db.get(MarketOrder, tid).phase == 'transit'
            assert db.scalar(select(func.count()).select_from(Mission).where(Mission.world_id == wid)) == 1
        arrival, home = travel_times(mid)
        forward(seller, wid, arrival)
        with sessions() as db:
            order, mission = db.get(MarketOrder, tid), db.get(Mission, mid)
            assert order.phase == 'settled' and order.settled_us == arrival
            assert order.delivered_milli == 10000 and order.seller_credits_milli == 7500
            assert order.buyer_refund_milli == 0
            assert db.get(Balance, (wid, bid, 'steel')).amount == 3010000
            assert not mission.loot and mission.status == 'returning'
            assert db.get(Army, aid).status == 'deployed'
            assert db.scalar(select(Ledger.game_us).where(Ledger.world_id == wid,
                Ledger.reason == 'market_goods_delivered')) == arrival
        forward(seller, wid, home)
        process_world(wid)
        with sessions.begin() as db:
            world, sender, catalog = context(db, wid, sid)
            order = db.get(MarketOrder, tid)
            at_us = db.get(WorldClock, wid).game_us
            settle_economy_timeline(db, world, sender, catalog, at_us)
            assert persistence.claim_payment(db, world, sender, catalog, order, at_us) == 7500
            assert persistence.claim_payment(db, world, sender, catalog, order, at_us) == 0
            assert db.get(Mission, mid).status == 'completed' and db.get(Army, aid).status == 'stationed'
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'market_goods_delivered')) == 1
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'admin_development_grant')) == 0


def test_partial_receiver_storage_returns_real_surviving_goods_and_refunds_undelivered_share():
    with player(admin=True) as seller, player(admin=True) as buyer:
        wid, sid, bid, aid, tid = setup(seller, buyer)
        # Audited capacity boundary fixture; sender's goods/carrier are normally paid.
        fill = admin_command(seller, f'/worlds/{wid}/resources', {'city_id': str(bid),
            'amounts': {'steel': 16996000}, 'reason': 'Leave four steel units of actual receiver storage'})
        assert fill.status_code == 200, fill.text
        mid = send(wid, sid, aid, tid)
        arrival, home = travel_times(mid)
        forward(seller, wid, arrival)
        with sessions() as db:
            order, mission = db.get(MarketOrder, tid), db.get(Mission, mid)
            assert (order.arrival_carried_milli, order.delivered_milli) == (10000, 4000)
            assert (order.seller_credits_milli, order.buyer_refund_milli) == (3000, 4500)
            assert mission.loot == {'steel': 6000} and mission.outcome == 'market_partial_delivery'
            assert db.get(Balance, (wid, bid, 'steel')).amount == 20000000
        forward(seller, wid, home)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status == 'completed' and mission.delivered['steel'] == 6000 * Q
            assert db.scalar(select(func.sum(Ledger.delta)).where(Ledger.world_id == wid,
                Ledger.reason == 'market_cargo_return', Ledger.resource == 'steel')) == 6000
            assert db.scalar(select(func.sum(Ledger.delta)).where(Ledger.world_id == wid,
                Ledger.reason == 'market_goods_delivered', Ledger.resource == 'steel')) == 4000


def test_recalled_convoy_refunds_once_and_physically_returns_goods_without_delivery():
    with player(admin=True) as seller, player(admin=True) as buyer:
        wid, sid, bid, aid, tid = setup(seller, buyer)
        mid = send(wid, sid, aid, tid)
        recalled = command(seller, f'/{wid}/missions/{mid}/recall', {})
        assert recalled.status_code == 200, recalled.text
        with sessions() as db:
            due = db.get(Mission, mid).due_us
        forward(seller, wid, due)
        with sessions() as db:
            order, mission = db.get(MarketOrder, tid), db.get(Mission, mid)
            assert order.phase == 'settled' and order.settled_us == mission.recalled_us
            assert order.delivered_milli == 0 and order.buyer_refund_milli == 7500
            assert mission.status == 'returning' and mission.loot == {'steel': 10000}
            receipt = order.settlement_event
        _, home = travel_times(mid)
        forward(seller, wid, home)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.delivered['steel'] == 10000 * Q
            assert db.get(MarketOrder, tid).settlement_event == receipt
            assert db.get(Balance, (wid, bid, 'steel')).amount == 3000000


def test_arrival_failure_rolls_back_both_cities_cargo_and_receipt_then_fresh_worker_delivers_once():
    with player(admin=True) as seller, player(admin=True) as buyer:
        wid, sid, bid, aid, tid = setup(seller, buyer)
        mid = send(wid, sid, aid, tid)
        arrival, _ = travel_times(mid)
        # Exact isolated clock boundary for a crash/restart drill, not a player control.
        with sessions.begin() as db:
            context(db, wid, sid)
            db.get(WorldClock, wid).game_us = arrival
        with sessions() as db:
            original_balances = list(db.execute(select(Balance.city_id, Balance.resource,
                Balance.amount, Balance.residual).where(Balance.world_id == wid)
                .order_by(Balance.city_id, Balance.resource)).all())
            original_checkpoints = {row.city_id: row.settled_us for row in db.scalars(
                select(EconomyCheckpoint).where(EconomyCheckpoint.world_id == wid))}
        with patch('app.market.shipments.save_state', side_effect=RuntimeError('interrupted receiver write')):
            with pytest.raises(RuntimeError, match='interrupted receiver'):
                process_world(wid)
        with sessions() as db:
            assert db.get(MarketOrder, tid).phase == 'transit'
            assert db.get(Mission, mid).step == 0 and db.get(Mission, mid).loot == {'steel': 10000}
            assert db.get(Balance, (wid, bid, 'steel')).amount == 3000000
            assert list(db.execute(select(Balance.city_id, Balance.resource, Balance.amount, Balance.residual)
                .where(Balance.world_id == wid).order_by(Balance.city_id, Balance.resource)).all()) == original_balances
            assert {row.city_id: row.settled_us for row in db.scalars(
                select(EconomyCheckpoint).where(EconomyCheckpoint.world_id == wid))} == original_checkpoints
        code = "from uuid import UUID; from app.worker import process_world; process_world(UUID('" + str(wid) + "'))"
        for _ in range(2):
            subprocess.run([sys.executable, '-c', code], check=True, timeout=60)
        with sessions() as db:
            assert db.get(MarketOrder, tid).settled_us == arrival
            assert db.get(Balance, (wid, bid, 'steel')).amount == 3010000
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'market_goods_delivered')) == 1


def test_real_attrition_destroys_convoy_and_refunds_goods_that_never_reached_buyer():
    with player(admin=True) as seller, player(admin=True) as buyer:
        wid, sid, bid, aid, tid = setup(seller, buyer)
        mid = send(wid, sid, aid, tid)
        with sessions.begin() as db:
            context(db, wid, sid)
            mission = db.get(Mission, mid)
            stock = stock_state(mission, decode(mission))
            # Explicit starvation boundary fixture; real attrition performs loss.
            stock.hungry_us = HOUR_US
            stock.abandoned['food'] = stock.abandoned.get('food', 0) + mission.supplies['food']
            mission.supplies = {**mission.supplies, 'food': 0}
            save_stock(mission, stock)
            due = mission.due_us
        forward(seller, wid, due)
        process_world(wid)
        with sessions() as db:
            mission, order = db.get(Mission, mid), db.get(MarketOrder, tid)
            assert mission.status == 'completed' and mission.outcome == 'destroyed'
            assert order.phase == 'settled' and order.arrival_carried_milli == 0
            assert order.delivered_milli == 0 and order.buyer_refund_milli == 7500
            assert db.get(Balance, (wid, bid, 'steel')).amount == 3000000
            assert db.scalar(select(func.sum(UnitLedger.delta)).where(UnitLedger.world_id == wid,
                UnitLedger.reason == 'mission_attrition')) == -1


def test_one_segment_receiver_catchup_cannot_skip_or_duplicate_the_arrival():
    with player(admin=True) as seller, player(admin=True) as buyer:
        wid, sid, bid, aid, tid = setup(seller, buyer)
        mid = send(wid, sid, aid, tid)
        arrival, _ = travel_times(mid)
        with sessions.begin() as db:
            context(db, wid, sid)
            db.get(WorldClock, wid).game_us = arrival
        receiver_blocked = False
        for _ in range(1000):
            with sessions.begin() as db:
                world, _, catalog = context(db, wid, sid)
                mission = db.get(Mission, mid)
                before = mission.step
                settle_events(db, world, catalog, arrival, event_limit=1, max_segments=1)
                receiver_time = db.get(EconomyCheckpoint, (wid, bid)).settled_us
                sender_time = db.get(EconomyCheckpoint, (wid, sid)).settled_us
                if (mission.step == before and mission.step + 1 == decode(mission).turn_index
                        and sender_time == mission.due_us and receiver_time < mission.due_us):
                    receiver_blocked = True
                    assert db.get(MarketOrder, tid).phase == 'transit'
                    assert db.get(Balance, (wid, bid, 'steel')).amount == 3000000
                if db.get(MarketOrder, tid).phase == 'settled':
                    assert receiver_time == arrival
                    break
        else:
            raise AssertionError('Bounded cross-city catch-up did not finish')
        assert receiver_blocked
        with sessions() as db:
            assert db.get(MarketOrder, tid).settled_us == arrival
            assert db.get(Balance, (wid, bid, 'steel')).amount == 3010000
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'market_goods_delivered')) == 1
