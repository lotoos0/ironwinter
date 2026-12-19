"""Public market commands with two ordinary accounts and an isolated test clock."""
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.cities.models import City, Ledger, Plot
from app.content import Catalog, catalog_id, load_catalog
from app.database import sessions
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.economy.kernel import replan_city
from app.main import app
from app.market.models import MarketOffer, MarketOrder
from app.military.models import Army, UnitStack
from app.security import origin
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from app.worker import process_world
from tests.test_city import command, player


def tick(wid, seconds):
    # Test harness only: no public-world time mutation endpoint is used/granted.
    with sessions.begin() as db:
        db.scalar(select(World).where(World.id == wid).with_for_update())
        db.get(WorldClock, wid).game_us += seconds * 1000000
    for _ in range(16):
        process_world(wid, wait_for_lock=True)


def setup(operator, seller, buyer, *, posts=True, ruleset='market-1'):
    with patch('app.worlds.service.secrets.randbits', return_value=46):
        response = operator.post('/api/v1/admin/worlds', json={'name': 'Physical Market API',
            'mode': 'public', 'ruleset': ruleset, 'reason': 'Isolated two ordinary account market integration'},
            headers={'Idempotency-Key': str(uuid4())})
    assert response.status_code == 201, response.text
    wid = UUID(response.json()['world_id'])
    prepare_traders(wid, seller, buyer, posts=posts)
    return wid


def prepare_traders(wid, seller, buyer, *, posts=True):
    with sessions.begin() as db:
        db.scalar(select(World).where(World.id == wid).with_for_update())
        clock = db.get(WorldClock, wid)
        clock.game_us, clock.paused = 0, True
    for client, name in [(seller, 'Seller Forge'), (buyer, 'Buyer Forge')]:
        reply = command(client, f'/{wid}/join', {'city_name': name, 'faction': 'foundry'})
        assert reply.status_code == 200, reply.text
    if posts:
        for client in [seller, buyer]:
            reply = command(client, f'/{wid}/city/construction', {'plot': 0, 'building': 'generator'})
            assert reply.status_code == 200, reply.text
        tick(wid, 2400)
        for client in [seller, buyer]:
            reply = command(client, f'/{wid}/city/survival', {'setting': 2, 'automation': True,
                'reserve_hours': 1, 'priorities': ['heating', 'food', 'civic', 'construction', 'extraction', 'industry']})
            assert reply.status_code == 200, reply.text
        for plot, kind in [(1, 'command_center'), (2, 'trading_post')]:
            for client in [seller, buyer]:
                reply = command(client, f'/{wid}/city/construction', {'plot': plot, 'building': kind})
                assert reply.status_code == 200, reply.text
            tick(wid, 1200)
        assert view(seller, wid)['operating'] and view(buyer, wid)['operating']


def view(client, wid):
    response = client.get(f'/api/v1/worlds/{wid}/market')
    assert response.status_code == 200, response.text
    return response.json()


def offer(client, wid, quantity=10000, *, key=None, resource='steel', price=750):
    response = command(client, f'/{wid}/market/offers', {'resource': resource,
        'quantity_milli': quantity, 'unit_price_milli': price}, key)
    assert response.status_code == 200, response.text
    return UUID(response.json()['result']['offer_id'])


def buy(client, wid, oid, quantity=10000, *, key=None):
    response = command(client, f'/{wid}/market/buy', {'offer_id': str(oid), 'quantity_milli': quantity}, key)
    assert response.status_code == 200, response.text
    return UUID(response.json()['result']['order_id'])


def test_market_catalog_requires_real_operating_facility_and_preserves_m5_snapshot():
    original = load_catalog('market-1')
    assert original.market.facility == 'trading_post'
    assert catalog_id(load_catalog('civic-progression-1')) == '9918fb2752e4b0f5bbb761c330a4555cb20a6bfa7db2d3931da3c2494da4f9dc'
    for change in ['missing', 'not_unique', 'no_workers', 'no_power', 'no_events']:
        data = original.model_dump()
        if change == 'missing':
            data['market']['facility'] = 'missing'
        elif change == 'no_events':
            data['npc'] = None
        else:
            definition = data['buildings']['trading_post']
            if change == 'not_unique':
                definition['unique'] = False
            elif change == 'no_workers':
                definition['workforce'] = 0
            else:
                definition['economy']['power_demand'] = 0
        with pytest.raises(ValidationError):
            Catalog.model_validate(data)


def test_real_public_book_private_contracts_cancel_refund_and_idempotent_resource_recovery():
    with player(admin=True) as operator, player() as seller, player() as buyer, player() as stranger:
        wid = setup(operator, seller, buyer)
        assert command(stranger, f'/{wid}/join', {'city_name': 'Book Reader', 'faction': 'iron_rail'}).status_code == 200
        key = uuid4()
        oid = offer(seller, wid, key=key)
        assert offer(seller, wid, key=key) == oid
        book = view(stranger, wid)
        assert len(book['offers']) == 1 and not book['orders'] and not book['own_offers']
        assert set(book['offers'][0]) == {'id', 'seller_city_id', 'seller_city_name', 'seller_faction',
            'x', 'y', 'resource', 'available_milli', 'unit_price_milli'}
        key = uuid4()
        tid = buy(buyer, wid, oid, 4000, key=key)
        assert buy(buyer, wid, oid, 4000, key=key) == tid
        assert view(buyer, wid)['orders'][0]['payment_milli'] == 3000
        assert not view(stranger, wid)['orders']
        assert command(stranger, f'/{wid}/market/orders/cancel', {'order_id': str(tid)}).status_code == 404
        assert command(buyer, f'/{wid}/market/offers/close', {'offer_id': str(oid)}).status_code == 404
        assert command(buyer, f'/{wid}/market/orders/claim', {'order_id': str(tid)}).status_code == 409
        cancel_key = uuid4()
        for _ in range(2):
            assert command(buyer, f'/{wid}/market/orders/cancel', {'order_id': str(tid)}, cancel_key).status_code == 200
        assert view(seller, wid)['own_offers'][0]['available_milli'] == 10000
        claimed = command(buyer, f'/{wid}/market/orders/claim', {'order_id': str(tid)})
        assert claimed.json()['result']['claimed_milli'] == 3000
        assert command(buyer, f'/{wid}/market/orders/claim', {'order_id': str(tid)}).json()['result']['claimed_milli'] == 0
        closed = command(seller, f'/{wid}/market/offers/close', {'offer_id': str(oid)})
        assert closed.status_code == 200 and closed.json()['result']['withdrawn_milli'] == 10000
        assert command(seller, f'/{wid}/market/offers/withdraw', {'offer_id': str(oid)}).json()['result']['withdrawn_milli'] == 0
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(MarketOffer).where(MarketOffer.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(MarketOrder).where(MarketOrder.world_id == wid)) == 1
            sums = dict(db.execute(select(Ledger.resource, func.sum(Ledger.delta)).where(
                Ledger.world_id == wid, Ledger.reason.like('market_%')).group_by(Ledger.resource)).all())
            assert sums == {'steel': 0, 'credits': 0}
        assert operator.post(f'/api/v1/admin/worlds/{wid}/advance', json={'seconds': 1,
            'reason': 'Public acceleration must stay forbidden'}, headers={'Idempotency-Key': str(uuid4())}).status_code == 403


def test_operating_gates_strict_inputs_book_capacity_and_limits_cannot_be_bypassed():
    with player(admin=True) as operator, player() as seller, player() as buyer:
        wid = setup(operator, seller, buyer, posts=False)
        assert not view(seller, wid)['operating']
        body = {'resource': 'steel', 'quantity_milli': 1000, 'unit_price_milli': 1000}
        denied = command(seller, f'/{wid}/market/offers', body)
        assert denied.status_code == 409 and denied.json()['detail'] == 'market_facility_unavailable'
        for changes in [{'quantity_milli': True}, {'quantity_milli': 1.5}, {'unit_price_milli': 0},
                        {'resource': 'credits'}, {'quantity_milli': 10**9 + 1}, {'payment_milli': 1}]:
            assert command(seller, f'/{wid}/market/offers', {**body, **changes}).status_code == 422
        wid = setup(operator, seller, buyer)
        first = offer(seller, wid, 3000000, resource='coal')
        denied = command(seller, f'/{wid}/market/offers', {**body, 'quantity_milli': 2000001})
        assert denied.status_code == 409 and denied.json()['detail'] == 'market_goods_capacity'
        assert command(seller, f'/{wid}/market/offers/close', {'offer_id': str(first)}).status_code == 200
        for _ in range(5):
            offer(seller, wid, 1)
        denied = command(seller, f'/{wid}/market/offers', body)
        assert denied.status_code == 409 and denied.json()['detail'] == 'market_offer_limit'
        assert seller.get(f'/api/v1/worlds/{wid}/market?resource=credits').status_code == 422
        assert seller.get(f'/api/v1/worlds/{wid}/market?limit=51').status_code == 422


def prepare_paid_convoy(wid, seller, buyer):
    for plot, kind in [(3, 'iron_mine'), (4, 'steelworks'), (5, 'vehicle_factory')]:
        built = command(seller, f'/{wid}/city/construction', {'plot': plot, 'building': kind})
        assert built.status_code == 200, built.text
        tick(wid, 1200)
    military = seller.get(f'/api/v1/worlds/{wid}/military').json()
    price = next(option['unit_cost'] for option in military['catalog'] if option['unit'] == 'supply_crawler')
    for _ in range(24):
        balances = view(seller, wid)['balances']
        if all(balances[resource] >= amount for resource, amount in price.items()):
            break
        tick(wid, 1800)
    else:
        raise AssertionError(('Normal industry did not fund carrier', price, view(seller, wid)))
    trained = command(seller, f'/{wid}/military/recruit', {'plot': 5, 'unit': 'supply_crawler', 'count': 1})
    assert trained.status_code == 200, trained.text
    tick(wid, 9000)
    army = command(seller, f'/{wid}/armies', {'name': 'Market Courier'})
    assert army.status_code == 200, army.text
    aid = army.json()['result']['army_id']
    with sessions() as db:
        sid = UUID(view(seller, wid)['city_id'])
        garrison = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == sid, Army.kind == 'garrison'))
    moved = command(seller, f'/{wid}/armies/transfer', {'source_id': str(garrison), 'target_id': aid,
        'unit': 'supply_crawler', 'count': 1})
    assert moved.status_code == 200, moved.text
    tid = buy(buyer, wid, offer(seller, wid))
    params = {'order_id': str(tid), 'army_id': aid}
    quote = seller.get(f'/api/v1/worlds/{wid}/market/shipment-quote', params=params)
    assert quote.status_code == 200, quote.text
    assert quote.json()['quantity_milli'] == 10000 and quote.json()['payment_milli'] == 7500
    assert buyer.get(f'/api/v1/worlds/{wid}/market/shipment-quote', params=params).status_code == 404
    return params, quote.json()['cost']


def dispatch_paid_convoy(wid, seller, buyer):
    params, costs = prepare_paid_convoy(wid, seller, buyer)
    tid = UUID(params['order_id'])
    key = uuid4()
    dispatched = command(seller, f'/{wid}/market/dispatch', params, key)
    assert dispatched.status_code == 200, dispatched.text
    assert command(seller, f'/{wid}/market/dispatch', params, key).json() == dispatched.json()
    mid = UUID(dispatched.json()['result']['mission_id'])
    assert view(buyer, wid)['orders'][0]['mission_id'] is None
    assert command(buyer, f'/{wid}/market/orders/cancel', {'order_id': str(tid)}).status_code == 409
    with sessions() as db:
        mission = db.get(Mission, mid)
        arrival = mission.started_us + sum(decode(mission).durations_us[:decode(mission).turn_index])
    return tid, arrival, costs


def convoy_home_time(db, wid, tid):
    order = db.get_one(MarketOrder, tid)
    trip = db.get_one(Mission, order.mission_id)
    assert trip.world_id == order.world_id == wid
    assert trip.city_id == order.seller_city_id and trip.kind == 'market_delivery'
    return trip.started_us + sum(decode(trip).durations_us)


def verify_convoy_return(wid, tid, arrival, home_time, *, completed):
    with sessions() as db:
        order = db.get_one(MarketOrder, tid)
        trip = db.get_one(Mission, order.mission_id)
        army = db.get_one(Army, trip.army_id)
        home = db.get_one(CityPosition, (wid, order.seller_city_id))
        plan = decode(trip)
        assert trip.world_id == order.world_id == army.world_id == wid
        assert army.city_id == trip.city_id == order.seller_city_id
        assert army.account_id == order.seller_account_id
        assert order.phase == 'settled' and order.settled_us == arrival
        assert trip.outcome == 'market_delivered' and not trip.loot and not trip.delivered
        assert db.get_one(UnitStack, (wid, army.id, 'supply_crawler')).count == 1
        assert plan.points[-1] == (home.x, home.y)
        if completed:
            assert trip.status == 'completed' and army.status == 'stationed'
            assert trip.settled_us == home_time and trip.step == len(plan.points) - 1
            assert trip.supplies == {'food': 0, 'fuel': 0}
        else:
            assert trip.status == 'returning' and army.status == 'deployed'
            assert plan.turn_index <= trip.step < len(plan.points) - 1
            assert trip.settled_us < home_time


def test_two_ordinary_accounts_use_real_http_convoy_delivery_then_collect_actual_payment():
    with player(admin=True) as operator, player() as seller, player() as buyer:
        wid = setup(operator, seller, buyer)
        tid, arrival, _ = dispatch_paid_convoy(wid, seller, buyer)
        with sessions() as db:
            current = db.get(WorldClock, wid).game_us
            home_time = convoy_home_time(db, wid, tid)
        tick(wid, (arrival - current + 999999) // 1000000)
        after = view(buyer, wid)['orders'][0]
        assert after['phase'] == 'settled' and after['delivered_milli'] == 10000
        assert after['settled_us'] == arrival
        claimed = command(seller, f'/{wid}/market/orders/claim', {'order_id': str(tid)})
        assert claimed.status_code == 200 and claimed.json()['result']['claimed_milli'] == 7500
        verify_convoy_return(wid, tid, arrival, home_time, completed=False)
        with sessions() as db:
            remaining = home_time - db.get_one(WorldClock, wid).game_us
        tick(wid, (remaining + 999999) // 1000000)
        verify_convoy_return(wid, tid, arrival, home_time, completed=True)
        repeated = command(seller, f'/{wid}/market/orders/claim', {'order_id': str(tid)})
        assert repeated.status_code == 200 and repeated.json()['result']['claimed_milli'] == 0
        with sessions() as db:
            assert db.scalar(select(func.sum(Ledger.delta)).where(Ledger.world_id == wid,
                Ledger.reason == 'market_goods_delivered')) == 10000
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'admin_development_grant')) == 0


def test_contract_slots_include_unclaimed_refunds_until_the_owner_collects_them():
    with player(admin=True) as operator, player() as seller, player() as buyer:
        wid = setup(operator, seller, buyer)
        oid = offer(seller, wid, 21)
        orders = [buy(buyer, wid, oid, 1) for _ in range(20)]
        assert view(buyer, wid)['orders_used'] == view(buyer, wid)['order_limit'] == 20
        body = {'offer_id': str(oid), 'quantity_milli': 1}
        denied = command(buyer, f'/{wid}/market/buy', body)
        assert denied.status_code == 409 and denied.json()['detail'] == 'market_order_limit'
        assert command(buyer, f'/{wid}/market/orders/cancel', {'order_id': str(orders[0])}).status_code == 200
        assert view(buyer, wid)['orders_used'] == 20
        assert command(buyer, f'/{wid}/market/buy', body).status_code == 409
        claimed = command(buyer, f'/{wid}/market/orders/claim', {'order_id': str(orders[0])})
        assert claimed.status_code == 200 and claimed.json()['result']['claimed_milli'] == 1
        assert view(buyer, wid)['orders_used'] == 19
        buy(buyer, wid, oid, 1)


def test_broken_facility_cannot_trap_cancelled_goods_or_payment_claims():
    with player(admin=True) as operator, player() as seller, player() as buyer:
        wid = setup(operator, seller, buyer)
        oid = offer(seller, wid)
        tid = buy(buyer, wid, oid)
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            catalog = world_catalog(db, world)
            for city in db.scalars(select(City).where(City.world_id == wid)):
                # Explicit damage boundary, not a player-authorized damage endpoint.
                db.get(Plot, (wid, city.id, 2)).condition = 0
                replan_city(db, world, city, catalog)
        assert not view(seller, wid)['operating'] and not view(buyer, wid)['operating']
        assert command(seller, f'/{wid}/market/orders/cancel', {'order_id': str(tid)}).status_code == 200
        assert command(buyer, f'/{wid}/market/orders/claim', {'order_id': str(tid)}).json()['result']['claimed_milli'] == 7500
        assert command(seller, f'/{wid}/market/offers/close', {'offer_id': str(oid)}).json()['result']['withdrawn_milli'] == 10000


def test_auth_csrf_inactive_snapshots_and_notify_failure_preserve_authoritative_state():
    with player(admin=True) as operator, player() as seller, player() as buyer:
        wid = setup(operator, seller, buyer)
        path = f'/api/v1/worlds/{wid}/market'
        with TestClient(app, base_url=origin) as anonymous:
            assert anonymous.get(path).status_code == 401
        body = {'resource': 'steel', 'quantity_milli': 10000, 'unit_price_milli': 750}
        for changes in [{'x-csrf-token': ''}, {'origin': 'https://invalid.example'}]:
            denied = seller.post(path + '/offers', json=body,
                headers={'Idempotency-Key': str(uuid4()), **changes})
            assert denied.status_code == 403
        before = view(seller, wid)
        for _ in range(3):
            assert view(seller, wid)['clock']['revision'] == before['clock']['revision']
        with patch('app.market.service.notify', side_effect=RuntimeError('interrupted market notification')):
            with pytest.raises(RuntimeError, match='interrupted market'):
                command(seller, f'/{wid}/market/offers', body)
        after = view(seller, wid)
        assert after['balances'] == before['balances'] and after['clock']['revision'] == before['clock']['revision']
        assert not after['own_offers']
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason.like('market_%'))) == 0
        old = operator.post('/api/v1/admin/worlds', json={'name': 'Retained M5 without market',
            'ruleset': 'civic-progression-1', 'reason': 'Verify inactive immutable market compatibility'},
            headers={'Idempotency-Key': str(uuid4())})
        assert old.status_code == 201
        old_id = old.json()['world_id']
        assert command(seller, f'/{old_id}/join', {'city_name': 'Old Hearth', 'faction': 'foundry'}).status_code == 200
        assert not seller.get(f'/api/v1/worlds/{old_id}/city').json()['market_available']
        inactive = seller.get(f'/api/v1/worlds/{old_id}/market')
        assert inactive.status_code == 409 and inactive.json()['detail'] == 'market_not_active'
