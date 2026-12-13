"""Ordinary two-city production, scouting, railway and escorted market shipment.

Only the internal catalog capability, seed 46 and simulation clock are fixtures.
"""
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.cities.models import Ledger
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.escort_defense import present
from app.diplomacy.escort_models import EscortOrder
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army, UnitLedger, UnitStack
from app.worlds.models import World
from tests.test_air_intercity import paid_aircraft
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_market_api import buy, offer, view
from tests.test_rail_intercity import build, finish, fund, paid_railway, recruit_army
from tests.test_rail_permissions import consent
from tests.test_reinforcement_paid_combat import scout


def deploy(wid, seller, provider, city_id, army_id, convoy):
    permission = command(seller, f'/{wid}/escorts/permissions', {
        'provider_city_id': str(city_id), 'allowed': True, 'convoy_mission_id': str(convoy)})
    assert permission.status_code == 200, permission.text
    grants = provider.get(f'/api/v1/worlds/{wid}/escorts/permissions?direction=incoming&active_only=true')
    grant, = grants.json()
    assert grant['id'] == permission.json()['result']['permission_id']
    params = {'army_id': str(army_id), 'convoy_mission_id': str(convoy), 'expected_permission_id': grant['id']}
    quoted = provider.get(f'/api/v1/worlds/{wid}/missions/escort-quote', params=params)
    assert quoted.status_code == 200, quoted.text
    quote = quoted.json()
    key = uuid4()
    body = {**params, 'confirm_risk': True, 'expected_revision': quote['world_revision']}
    sent = command(provider, f'/{wid}/missions/escort', body, key)
    assert sent.status_code == 200, sent.text
    assert command(provider, f'/{wid}/missions/escort', body, key).json() == sent.json()
    mid = UUID(sent.json()['result']['mission_id'])
    with sessions() as db:
        trip = db.get(Mission, mid)
        plan = decode(trip)
        assert plan.duration_us == quote['duration_us']
        assert plan.points[plan.turn_index] == (quote['target']['x'], quote['target']['y'])
        assert trip.city_id == city_id and trip.army_id == army_id
        assert db.get(EscortOrder, (wid, mid)).convoy_mission_id == convoy
        charges = db.execute(select(Ledger.resource, Ledger.delta).where(
            Ledger.world_id == wid, Ledger.city_id == city_id, Ledger.correlation_id == mid,
            Ledger.reason == 'mission_supply_reservation')).all()
        assert sorted(charges) == sorted((r, -v) for r, v in quote['cost'].items() if v)
        assert plan.follow_end > plan.turn_index
        return mid, trip.started_us + quote['outward_us']


def internal_catalog():
    data = load_catalog('interception-1').model_dump(exclude_unset=True)
    data['version'] = 'escort-progression-fixture'
    data['escort'] = {'algorithm': 'escort-1', 'maximum_active_grants': 16}
    return patch('app.worlds.service.load_catalog', return_value=Catalog.model_validate(data))


def test_paid_air_escort_meets_incoming_ground_delivery():
    with player(admin=True) as operator, player() as seller, player() as buyer:
        with internal_catalog():
            wid, bid, balloon = paid_aircraft(operator, buyer, seller, ruleset='interception-1')
        sid = UUID(view(seller, wid)['city_id'])
        build(seller, wid, 5, 'barracks')
        carrier = recruit_army(seller, wid, sid, 5, 'frost_riflemen')
        fund(buyer, wid, {'food': 20000, 'fuel': 20000})
        fund(seller, wid, {'food': 20000})
        for client, army, target in [(buyer, balloon, sid), (seller, carrier, bid)]:
            with sessions() as db:
                pos = db.get(CityPosition, (wid, target))
                destination = (pos.x, pos.y)
            finish(wid, scout(client, wid, army, destination))
        order = buy(buyer, wid, offer(seller, wid, 1000, resource='food'), 1000)
        sent = command(seller, f'/{wid}/market/dispatch', {'order_id': str(order), 'army_id': carrier})
        assert sent.status_code == 200, sent.text
        convoy = UUID(sent.json()['result']['mission_id'])
        air, meeting = deploy(wid, seller, buyer, bid, UUID(balloon), convoy)
        at(wid, meeting)
        with sessions() as db:
            trip = db.get(Mission, convoy)
            assert trip.loot == {'food': 1000} and trip.status == 'outbound'
            assert [m.id for _, m in present(db, db.get(World, wid), trip, meeting)] == [air]
        for mid in (convoy, air):
            finish(wid, mid)
        receipt = next(r for r in view(buyer, wid)['orders'] if r['id'] == str(order))
        assert receipt['phase'] == 'settled' and receipt['delivered_milli'] == 1000
        with sessions() as db:
            assert db.get(Mission, air).outcome == 'escorted'
            assert db.get(Army, UUID(balloon)).status == 'stationed'
            assert db.get(UnitStack, (wid, UUID(balloon), 'scout_balloon')).count == 1


def test_paid_ground_and_rail_escorts_meet_same_market_convoy():
    with player(admin=True) as operator, player() as seller, player() as buyer:
        with internal_catalog():
            wid, sid, bid, train, tracks = paid_railway(operator, seller, buyer, ruleset='interception-1')
        assert consent(buyer, wid, sid).status_code == 200
        for client in (seller, buyer):
            fund(client, wid, {'food': 20000, 'fuel': 20000})
        with sessions() as db:
            carrier, guard = [db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == cid,
                Army.name == 'Paid supply_crawler')) for cid in (sid, bid)]
        order = buy(buyer, wid, offer(seller, wid))
        sent = command(seller, f'/{wid}/market/dispatch', {'order_id': str(order), 'army_id': str(carrier)})
        assert sent.status_code == 200, sent.text
        convoy = UUID(sent.json()['result']['mission_id'])
        rail, first = deploy(wid, seller, seller, sid, UUID(train), convoy)
        ground, second = deploy(wid, seller, buyer, bid, guard, convoy)
        assert first < second
        for when, expected in [(first, {rail}), (second, {rail, ground})]:
            at(wid, when)
            with sessions() as db:
                trip = db.get(Mission, convoy)
                assert trip.status == 'outbound' and trip.loot == {'steel': 10000}
                assert {m.id for _, m in present(db, db.get(World, wid), trip, when)} == expected
                assert set(decode(db.get(Mission, rail)).points) <= set(tracks)
        for mid in (convoy, rail, ground):
            finish(wid, mid)
        receipt = next(r for r in view(buyer, wid)['orders'] if r['id'] == str(order))
        assert receipt['phase'] == 'settled' and receipt['delivered_milli'] == 10000
        for amount in (7500, 0):
            claim = command(seller, f'/{wid}/market/orders/claim', {'order_id': str(order)})
            assert claim.json()['result']['claimed_milli'] == amount
        with sessions() as db:
            for mid in (rail, ground):
                trip = db.get(Mission, mid)
                assert trip.outcome == 'escorted'
                assert db.get(Army, trip.army_id).status == 'stationed'
            trained = dict(db.execute(select(UnitLedger.unit, func.sum(UnitLedger.delta)).where(
                UnitLedger.world_id == wid, UnitLedger.reason == 'recruitment').group_by(UnitLedger.unit)).all())
            assert trained == {'freight_train': 1, 'supply_crawler': 2}
            for ledger in (UnitLedger, Ledger):
                assert not db.scalar(select(ledger.reason).where(ledger.world_id == wid,
                    ledger.reason.like('%fixture%') | ledger.reason.like('admin%')))
