"""Three ordinary accounts: paid economy/armies/scouting/convoy/interception.

Only unpublished source-at-creation, seed46 and an isolated monotonic clock are
fixtures. Native plans select a reachable meeting as a test oracle; no public
future-route forecast, stock/unit/position/observation/result grant is used.
"""
from uuid import UUID, uuid4
from unittest.mock import patch

from sqlalchemy import func, select

from app.cities.models import Ledger
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.interception_battles import InterceptionBattle
from app.exploration.mission_queue import decode
from app.exploration.mission_schemas import DispatchScout
from app.exploration.mission_service import quoted_plan
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.geography import spawn_slots
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.market.models import MarketOrder
from app.military.models import Army, UnitLedger
from app.cities.models import City
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attack_progression import paid_prepared, owned_army, new_worker_at, refresh_paid_sight
from tests.test_market_api import offer, buy
from tests.test_rail_intercity import build, priorities, fund
from tests.test_relations_api import act


def finish(wid, mid):
    for _ in range(256):
        with sessions() as db:
            trip = db.get(Mission, mid)
            if trip.status == 'completed':
                return
            due = max(db.get(WorldClock, wid).game_us, trip.due_us)
        new_worker_at(wid, due)
    raise AssertionError('Paid physical mission did not complete')


def test_paid_three_party_convoy_loss_refunds_only_buyer_and_returns_real_loot_to_interceptor():
    base = load_catalog('commander-capture-1').model_dump(exclude_unset=True)
    base['version'] = 'interception-paid-three-party-fixture'
    base['interception'] = {'algorithm': 'interception-1', 'maximum_active_orders': 16, 'maximum_patrol_seconds': 3600}
    source = Catalog.model_validate(base)
    with player(admin=True) as operator, player() as attacker, player() as seller, player() as buyer:
        with patch('app.worlds.service.load_catalog', return_value=source):
            wid, aid, sid, army, _ = paid_prepared(operator, attacker, seller, ruleset='commander-capture-1')
        joined = command(buyer, f'/{wid}/join', {'city_name': 'Independent Paid Buyer', 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
        bid = UUID(joined.json()['result']['city_id'])
        assert len({aid, sid, bid}) == 3
        for plot, kind in [(0, 'generator'), (1, 'command_center'), (2, 'trading_post')]:
            build(buyer, wid, plot, kind)
        priorities(buyer, wid)
        build(seller, wid, 1, 'command_center')
        build(seller, wid, 10, 'trading_post')
        priorities(seller, wid)
        with sessions() as db:
            garrison = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == sid, Army.kind == 'garrison'))
            scout = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == aid, Army.name == 'Paid attack scout'))
        carrier = owned_army(seller, wid, garrison, 1, 'Paid independent merchant convoy')
        # Pay/accumulate stock before launching a moving target; never pause a
        # convoy to obtain provisions or refresh an expiring dispatch quote.
        fund(attacker, wid, {'food': 100000})
        fund(seller, wid, {'steel': 1000, 'food': 20000})
        refresh_paid_sight(attacker, wid, scout, sid)
        assert act(seller, wid, aid, 'declare_war', 0).status_code == 200
        oid = offer(seller, wid, 1000)
        order_id = buy(buyer, wid, oid, 1000)
        shipped = command(seller, f'/{wid}/market/dispatch', {'order_id': str(order_id), 'army_id': carrier})
        assert shipped.status_code == 200, shipped.text
        tid = UUID(shipped.json()['result']['mission_id'])
        with sessions() as db:
            seller_position = db.get(CityPosition, (wid, sid))
            extent = {'x': max(0, min(224, seller_position.x-16)),
                'y': max(0, min(224, seller_position.y-16)), 'width': 32, 'height': 32}
        contacts = attacker.get(f'/api/v1/worlds/{wid}/formations', params=extent)
        assert contacts.status_code == 200 and not contacts.json()['catching_up'], contacts.text
        seen = next(row for row in contacts.json()['contacts'] if row['mission_id'] == str(tid))
        assert seen['city_id'] == str(sid)
        with sessions() as db:
            world = db.get(World, wid)
            city, catalog = db.get(City, aid), world_catalog(db, world)
            target = db.get(Mission, tid)
            home = db.get(CityPosition, (wid, aid))
            route = decode(target)
            now = db.get(WorldClock, wid).game_us
            target_us = target.started_us
            meeting = None
            for step, point in enumerate(route.points[:route.turn_index]):
                if step:
                    target_us += route.durations_us[step-1]
                if point == (home.x, home.y):
                    continue
                own = quoted_plan(db, world, city, catalog,
                    DispatchScout(army_id=UUID(army), x=point[0], y=point[1]), now, patrol_seconds=3600)
                arrival = now+sum(own.durations_us[:own.turn_index])
                if arrival <= target_us < arrival+3600_000_000:
                    meeting = point, target_us
                    break
            assert meeting is not None, 'Natural three-city geometry has no reachable patrol window'
        point, collision_us = meeting
        params = {'army_id': army, 'target_mission_id': str(tid), 'x': point[0], 'y': point[1], 'patrol_seconds': 3600}
        quote = attacker.get(f'/api/v1/worlds/{wid}/missions/interception-quote', params=params)
        assert quote.status_code == 200, quote.text
        q = quote.json()
        key = uuid4()
        payload = {**params, 'confirm_losses': True, 'expected_revision': q['world_revision'], 'expected_pair_revision': q['pair_revision']}
        sent = command(attacker, f'/{wid}/missions/interception', payload, key)
        assert sent.status_code == 200, sent.text
        assert command(attacker, f'/{wid}/missions/interception', payload, key).json() == sent.json()
        mid = UUID(sent.json()['result']['mission_id'])
        new_worker_at(wid, collision_us)
        with sessions() as db:
            receipt = db.get(InterceptionBattle, (wid, mid))
            assert receipt is not None and receipt.loot == {'steel': 1000}
            report_ids = receipt.attacker_battle_id, receipt.defender_battle_id
            order = db.get(MarketOrder, order_id)
            assert len({order.buyer_account_id, order.seller_account_id, db.get(City, aid).account_id}) == 3
            assert order.delivered_milli == order.seller_credits_milli == 0
            assert order.buyer_refund_milli == order.payment_milli
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.world_id == wid, Ledger.reason == 'interception_loot')) == 0
        for client, report_id in zip((attacker, seller), report_ids, strict=True):
            replay = client.get(f'/api/v1/worlds/{wid}/reports/{report_id}/replay')
            assert replay.status_code == 200 and replay.json()['matches'], replay.text
        assert command(attacker, f'/{wid}/market/orders/claim', {'order_id': str(order_id)}).status_code == 404
        assert buyer.get(f'/api/v1/worlds/{wid}/interceptions?direction=incoming').json() == []
        refund_key = uuid4()
        refund = command(buyer, f'/{wid}/market/orders/claim', {'order_id': str(order_id)}, refund_key)
        assert refund.status_code == 200 and refund.json()['result']['claimed_milli'] == 750
        assert command(buyer, f'/{wid}/market/orders/claim', {'order_id': str(order_id)}, refund_key).json() == refund.json()
        assert command(buyer, f'/{wid}/market/orders/claim', {'order_id': str(order_id)}).json()['result']['claimed_milli'] == 0
        finish(wid, mid)
        finish(wid, tid)
        with sessions() as db:
            trip = db.get(Mission, mid)
            assert trip.delivered.get('steel', 0)+stock_state(trip, decode(trip)).abandoned.get('steel', 0) == 1000*Q
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == wid, UnitLedger.reason.like('%fixture%'))) == 0
            assert db.scalar(select(func.sum(UnitLedger.delta)).where(
                UnitLedger.world_id == wid, UnitLedger.reason == 'recruitment')) == 102
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.world_id == wid, Ledger.reason == 'admin_resource_grant')) == 0
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.world_id == wid, Ledger.reason.like('%fixture%'))) == 0
            assert tuple((db.get(CityPosition, (wid, city_id)).x, db.get(CityPosition, (wid, city_id)).y)
                for city_id in (aid, sid, bid)) == spawn_slots(46)[:3]
