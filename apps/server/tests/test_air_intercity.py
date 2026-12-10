"""Ordinary paid aircraft progression and physical intercity market delivery."""
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import Ledger
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import save_stock, stock_state
from app.exploration.missions import Mission
from app.market.models import MarketOrder
from app.military.models import Army, UnitLedger
from app.weather.engine import HOUR_US
from app.worlds.models import WorldClock
from tests.test_city import command, player
from tests.test_market_api import buy, offer, setup, tick, view
from tests.test_rail_intercity import build, finish, finish_job, fund, priorities, recruit_army


def paid_aircraft(operator, seller, buyer, *, ruleset='rail-1'):
    wid = setup(operator, seller, buyer, posts=False, ruleset=ruleset)
    sid = UUID(view(seller, wid)['city_id'])
    for client in [seller, buyer]:
        build(client, wid, 0, 'generator')
        priorities(client, wid)
        build(client, wid, 1, 'command_center')
    for plot, kind in [(2, 'coal_mine'), (3, 'greenhouse'), (2, 'coal_mine'),
                       (4, 'trading_post')]:
        build(buyer, wid, plot, kind)
    # All twelve real plots, no demolished/replaced dependencies or grants.
    for plot, kind in [(2, 'coal_mine'), (3, 'greenhouse'), (4, 'iron_mine'),
                       (5, 'steelworks'), (2, 'coal_mine'), (2, 'coal_mine'),
                       (2, 'coal_mine'), (6, 'workshop'), (5, 'steelworks'),
                       (4, 'iron_mine'), (7, 'research_institute')]:
        build(seller, wid, plot, kind)
    for technology in ['field_optics', 'recon_aeronautics']:
        research = seller.get(f'/api/v1/worlds/{wid}/research')
        assert research.status_code == 200, research.text
        option = next(row for row in research.json()['options'] if row['technology'] == technology)
        fund(seller, wid, option['cost'])
        started = command(seller, f'/{wid}/research', {'technology': technology})
        assert started.status_code == 200, started.text
        finish_job(wid, UUID(started.json()['result']['job_id']))
    for plot, kind in [(1, 'command_center'), (8, 'oil_derrick'),
                       (9, 'refinery'), (10, 'airfield'), (11, 'trading_post')]:
        build(seller, wid, plot, kind)
    balloon = recruit_army(seller, wid, sid, 10, 'scout_balloon')
    return wid, sid, balloon


@pytest.mark.parametrize('loss_kind', ['destroyed', 'partial'])
def test_normal_two_ordinary_players_research_train_and_deliver_paid_air_trade(loss_kind):
    with player(admin=True) as operator, player() as seller, player() as buyer:
        wid, sid, balloon = paid_aircraft(operator, seller, buyer)
        tid = buy(buyer, wid, offer(seller, wid, quantity=1000), quantity=1000)
        params = {'order_id': str(tid), 'army_id': balloon}
        quoted = seller.get(f'/api/v1/worlds/{wid}/market/shipment-quote', params=params)
        assert quoted.status_code == 200, quoted.text
        key = uuid4()
        sent = command(seller, f'/{wid}/market/dispatch', params, key)
        assert sent.status_code == 200, sent.text
        assert command(seller, f'/{wid}/market/dispatch', params, key).json() == sent.json()
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            mission = db.get(Mission, mid)
            plan = decode(mission)
            assert plan.fuel_per_hour > 0 and plan.turn_index >= 10
            assert mission.loot == {'steel': 1000}
            arrival = mission.started_us + sum(plan.durations_us[:plan.turn_index])
            # The isolated clock has not advanced since dispatch.
            departure = mission.started_us
        tick(wid, max(0, (arrival-departure)//1000000-1))
        with sessions() as db:
            assert db.get(MarketOrder, tid).delivered_milli == 0
        finish(wid, mid)
        order = next(row for row in view(buyer, wid)['orders'] if row['id'] == str(tid))
        assert order['delivered_milli'] == 1000 and order['phase'] == 'settled'
        claimed = command(seller, f'/{wid}/market/orders/claim', {'order_id': str(tid)})
        assert claimed.status_code == 200 and claimed.json()['result']['claimed_milli'] == 750
        # Reuse the actually returned paid aircraft; a recalled flight must
        # refund the buyer while physically carrying the goods back home.
        recalled_order = buy(buyer, wid, offer(seller, wid, quantity=1000), quantity=1000)
        sent = command(seller, f'/{wid}/market/dispatch',
            {'order_id': str(recalled_order), 'army_id': balloon})
        assert sent.status_code == 200, sent.text
        recalled_mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            first_leg = decode(db.get(Mission, recalled_mid)).durations_us[0]
        tick(wid, (first_leg+999999)//1000000)
        with sessions() as db:
            assert db.get(Mission, recalled_mid).step > 0
        recall = command(seller, f'/{wid}/missions/{recalled_mid}/recall', {})
        assert recall.status_code == 200, recall.text
        with sessions() as db:
            due = db.get(Mission, recalled_mid).due_us
            now = db.get(WorldClock, wid).game_us
        tick(wid, (due-now+999999)//1000000)
        with sessions() as db:
            mission, order = db.get(Mission, recalled_mid), db.get(MarketOrder, recalled_order)
            assert mission.status == 'returning' and mission.loot == {'steel': 1000}
            assert order.delivered_milli == 0 and order.buyer_refund_milli == 750
            receipt = order.settlement_event
            home = mission.recalled_us + decode(mission).duration_us
            now = db.get(WorldClock, wid).game_us
        tick(wid, max(0, (home-now+999999)//1000000))
        with sessions() as db:
            assert db.get(Mission, recalled_mid).status == 'completed'
            assert db.get(Mission, recalled_mid).delivered['steel'] == 1000 * Q
            assert db.get(MarketOrder, recalled_order).settlement_event == receipt
            assert db.get(Army, UUID(balloon)).status == 'stationed'
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.world_id == wid, Ledger.reason == 'admin_development_grant')) == 0
        quantity = 1000
        if loss_kind == 'partial':
            extra = recruit_army(seller, wid, sid, 10, 'scout_balloon')
            moved = command(seller, f'/{wid}/armies/transfer', {
                'source_id': extra, 'target_id': balloon, 'unit': 'scout_balloon', 'count': 1})
            assert moved.status_code == 200, moved.text
            quantity = 20000
        lost_order = buy(buyer, wid, offer(seller, wid, quantity=quantity), quantity=quantity)
        sent = command(seller, f'/{wid}/market/dispatch',
            {'order_id': str(lost_order), 'army_id': balloon})
        assert sent.status_code == 200, sent.text
        lost_mid = UUID(sent.json()['result']['mission_id'])
        with sessions.begin() as db:
            mission = db.get(Mission, lost_mid)
            stock = stock_state(mission, decode(mission))
            # Explicit isolated starvation boundary, separate from the normal
            # acquisition/delivery above. Real worker attrition causes the loss.
            stock.hungry_us = HOUR_US
            stock.abandoned['food'] = stock.abandoned.get('food', 0) + mission.supplies['food']
            mission.supplies = {**mission.supplies, 'food': 0}
            save_stock(mission, stock)
            due, now = mission.due_us, db.get(WorldClock, wid).game_us
        tick(wid, (due-now+999999)//1000000)
        # Repeated worker processing must not create another refund or casualty.
        tick(wid, 0)
        with sessions() as db:
            mission, order = db.get(Mission, lost_mid), db.get(MarketOrder, lost_order)
            assert db.scalar(select(func.sum(UnitLedger.delta)).where(
                UnitLedger.world_id == wid, UnitLedger.reason == 'mission_attrition')) == -1
            if loss_kind == 'destroyed':
                assert mission.status == 'completed' and mission.outcome == 'destroyed'
                assert order.delivered_milli == 0 and order.buyer_refund_milli == 750
                assert order.seller_credits_milli == 0 and order.arrival_carried_milli == 0
                return
            # One actually lost aircraft reduces capacity. The worker abandons
            # excess cargo; no test writes a fabricated surviving goods amount.
            surviving = mission.loot['steel']
            assert 0 < surviving < quantity
            assert stock_state(mission, decode(mission)).abandoned['steel'] == (quantity-surviving) * Q
            assert order.delivered_milli == 0 and mission.status == 'outbound'
            arrival = mission.started_us + sum(decode(mission).durations_us[:decode(mission).turn_index])
            now = db.get(WorldClock, wid).game_us
        tick(wid, (arrival-now+999999)//1000000)
        with sessions() as db:
            order = db.get(MarketOrder, lost_order)
            assert order.phase == 'settled' and order.delivered_milli == surviving
            assert order.seller_credits_milli == order.payment_milli * surviving // quantity
            assert order.seller_credits_milli + order.buyer_refund_milli == order.payment_milli
            assert 0 < order.buyer_refund_milli < order.payment_milli
            settlement = order.settlement_event
        # Later carrier loss cannot reverse goods already unloaded or payment.
        finish(wid, lost_mid)
        tick(wid, 0)
        with sessions() as db:
            order = db.get(MarketOrder, lost_order)
            assert order.settlement_event == settlement and order.delivered_milli == surviving
            assert order.seller_credits_milli == order.payment_milli * surviving // quantity
