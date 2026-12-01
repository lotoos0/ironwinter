"""Normal authored intercity rail trade: no free stocks, units, observations or moved cities."""
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import select

from app.content import load_catalog
from app.database import sessions
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army
from app.simulation.models import Job
from app.worlds.models import WorldClock
from tests.test_city import command, player
from tests.test_market_api import buy, offer, setup, tick, view
from tests.test_rail_permissions import consent


def priorities(client, wid, industry=False, funding=False):
    order = (['heating', 'food', 'extraction', 'industry', 'civic', 'construction'] if funding else
        ['heating', 'industry', 'food', 'civic', 'construction', 'extraction'] if industry else
        ['heating', 'food', 'civic', 'construction', 'extraction', 'industry'])
    result = command(client, f'/{wid}/city/survival', {'setting': 2, 'automation': True,
        'reserve_hours': 1, 'priorities': order})
    assert result.status_code == 200, result.text


def build(client, wid, plot, kind):
    state = client.get(f'/api/v1/worlds/{wid}/city').json()
    definition = next(p for p in state['plots'] if p['number'] == plot)
    quote = next(q for q in definition['quotes'] if q['building'] == kind)
    fund(client, wid, quote['cost'])
    result = command(client, f'/{wid}/city/construction', {'plot': plot, 'building': kind})
    assert result.status_code == 200, (kind, result.text)
    tick(wid, load_catalog('rail-1').buildings[kind].seconds + 600)
    finish_job(wid, UUID(result.json()['result']['job_id']))


def finish_job(wid, jid):
    for _ in range(80):
        with sessions() as db:
            job = db.get(Job, jid)
            if job.status == 'completed':
                return
            diagnostics = (job.kind, job.status, job.paused_reason, job.remaining_work_us)
        tick(wid, 1800)
    raise AssertionError(('Actual work did not complete', diagnostics))


def fund(client, wid, cost):
    changed = False
    for _ in range(80):
        balances = view(client, wid)['balances']
        if all(balances[r] >= amount for r, amount in cost.items()):
            if changed:
                priorities(client, wid)
            return
        if not changed:
            priorities(client, wid, funding=True)
            changed = True
        # Like the accepted M5 full-progression path, wait for real authored
        # income in bounded offline batches rather than assume a short payback.
        tick(wid, 6 * 3600)
    raise AssertionError(('Normal production did not fund cost', cost, balances))


def recruit_army(client, wid, cid, plot, unit):
    # Reserve actual training crews through the normal player priority control;
    # a developed city has bounded workforce and actual facility efficiency.
    military = client.get(f'/api/v1/worlds/{wid}/military').json()
    cost = next(row['unit_cost'] for row in military['catalog'] if row['unit'] == unit)
    fund(client, wid, cost)
    priorities(client, wid, industry=True)
    result = command(client, f'/{wid}/military/recruit', {'plot': plot, 'unit': unit, 'count': 1})
    assert result.status_code == 200, result.text
    tick(wid, load_catalog('rail-1').military.units[unit].seconds + 600)
    finish_job(wid, UUID(result.json()['result']['job_id']))
    priorities(client, wid)
    formed = command(client, f'/{wid}/armies', {'name': 'Paid ' + unit})
    assert formed.status_code == 200, formed.text
    aid = formed.json()['result']['army_id']
    with sessions() as db:
        garrison = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == cid, Army.kind == 'garrison'))
    moved = command(client, f'/{wid}/armies/transfer', {'source_id': str(garrison), 'target_id': aid,
        'unit': unit, 'count': 1})
    assert moved.status_code == 200, moved.text
    return aid


def finish(wid, mid):
    with sessions() as db:
        mission = db.get(Mission, mid)
        end = mission.started_us + decode(mission).duration_us
        current = db.get(WorldClock, wid).game_us
    tick(wid, max(0, (end - current + 999999) // 1000000))
    with sessions() as db:
        assert db.get(Mission, mid).status == 'completed'


def test_normal_two_ordinary_players_discover_build_share_and_deliver_paid_train_trade():
    with player(admin=True) as operator, player() as seller, player() as buyer:
        # Source snapshot selection only; ordinary preview creation stays gated.
        with patch('app.worlds.service.load_catalog', return_value=load_catalog('rail-1')):
            wid = setup(operator, seller, buyer, posts=False)
        sid, bid = UUID(view(seller, wid)['city_id']), UUID(view(buyer, wid)['city_id'])
        for client in [seller, buyer]:
            build(client, wid, 0, 'generator')
            priorities(client, wid)
            for plot, kind in [(1, 'command_center'), (2, 'coal_mine'),
                                   (3, 'housing'), (4, 'greenhouse'), (5, 'iron_mine'), (6, 'steelworks'),
                                   (9, 'power_plant'), (2, 'coal_mine'), (2, 'coal_mine'),
                                   (2, 'coal_mine'), (7, 'workshop'),
                               (6, 'steelworks'), (5, 'iron_mine')]:
                build(client, wid, plot, kind)
        for client in [seller, buyer]:
            build(client, wid, 1, 'command_center')
            build(client, wid, 10, 'vehicle_factory')
            build(client, wid, 11, 'trading_post')
        for client in [seller, buyer]:
            build(client, wid, 8, 'railway_station')
        with sessions() as db:
            source = db.get(CityPosition, (wid, sid))
            receiver = db.get(CityPosition, (wid, bid))
            start, target = (source.x, source.y), (receiver.x, receiver.y)
            assert start != target and abs(start[0]-target[0])+abs(start[1]-target[1]) >= 10
        scouts = [(seller, sid, target), (buyer, bid, start)]
        route = None
        for client, cid, destination in scouts:
            aid = recruit_army(client, wid, cid, 10, 'supply_crawler')
            sent = command(client, f'/{wid}/missions/scout', {'army_id': aid, 'x': destination[0], 'y': destination[1]})
            assert sent.status_code == 200, sent.text
            mid = UUID(sent.json()['result']['mission_id'])
            if client is seller:
                with sessions() as db:
                    plan = decode(db.get(Mission, mid))
                    route = plan.points[:plan.turn_index + 1]
            finish(wid, mid)
        assert route and len(route) - 1 <= load_catalog('rail-1').rail.maximum_order_edges
        for client, other in [(seller, bid), (buyer, sid)]:
            known = client.get(f'/api/v1/worlds/{wid}/rail/contacts').json()
            assert any(row['city_id'] == str(other) for row in known)
        train = recruit_army(seller, wid, sid, 10, 'freight_train')
        for client, points in [(seller, route[:-1]), (buyer, tuple(reversed(route[-2:])) )]:
            body = {'plot': 8, 'points': [{'x': x, 'y': y} for x, y in points]}
            quoted_work = client.post(f'/api/v1/worlds/{wid}/rail/build-quote', json=body)
            assert quoted_work.status_code == 200, quoted_work.text
            fund(client, wid, quoted_work.json()['cost'])
            reserved = command(client, f'/{wid}/rail/build', body)
            assert reserved.status_code == 200, reserved.text
            tick(wid, 600 * (len(points)-1) + 3600)
            finish_job(wid, UUID(reserved.json()['result']['job_id']))
        tid = buy(buyer, wid, offer(seller, wid))
        params = {'order_id': str(tid), 'army_id': train}
        denied = seller.get(f'/api/v1/worlds/{wid}/market/shipment-quote', params=params)
        assert denied.status_code == 409 and denied.json()['detail'] == 'rail_requires_tracks'
        assert consent(buyer, wid, sid).status_code == 200
        quoted = seller.get(f'/api/v1/worlds/{wid}/market/shipment-quote', params=params)
        assert quoted.status_code == 200, quoted.text
        key = uuid4()
        sent = command(seller, f'/{wid}/market/dispatch', params, key)
        assert sent.status_code == 200, sent.text
        assert command(seller, f'/{wid}/market/dispatch', params, key).json() == sent.json()
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            assert decode(db.get(Mission, mid)).points[:len(route)] == route
        finish(wid, mid)
        order = next(row for row in view(buyer, wid)['orders'] if row['id'] == str(tid))
        assert order['delivered_milli'] == 10000 and order['phase'] == 'settled'
        claimed = command(seller, f'/{wid}/market/orders/claim', {'order_id': str(tid)})
        assert claimed.status_code == 200 and claimed.json()['result']['claimed_milli'] == 7500
