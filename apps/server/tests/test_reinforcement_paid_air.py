"""Paid aircraft support: only source, seed46 and monotonic clock are fixtures.

No force/resource/intelligence/position or movement result is granted. This is
not selectable-source, combat, rail or complete reinforcement acceptance.
"""
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.cities.models import Ledger
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.reinforcement_models import ReinforcementOrder, ReinforcementStation
from app.economy.engine import FACTOR
from app.exploration.mission_queue import decode, dispatch_plan
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army, UnitLedger, UnitStack
from app.worlds.models import WorldClock
from tests.test_air_intercity import paid_aircraft
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_market_api import view
from tests.test_rail_intercity import build, fund, recruit_army


def test_paid_aircraft_and_ground_army_discover_support_and_return_under_separate_consent():
    data = load_catalog('commander-capture-1').model_dump(exclude_unset=True)
    data['version'] = 'reinforcement-paid-air-fixture'
    data['reinforcement'] = {'algorithm': 'reinforcement-1', 'maximum_active_grants': 32,
        'maximum_active_orders': 16, 'maximum_station_seconds': 3600}
    source = Catalog.model_validate(data)
    with player(admin=True) as operator, player() as provider, player() as host:
        with patch('app.worlds.service.load_catalog', return_value=source):
            wid, cid, aircraft = paid_aircraft(operator, provider, host, ruleset='commander-capture-1')
        recipient = UUID(view(host, wid)['city_id'])
        with sessions() as db:
            positions = tuple((db.get(CityPosition, (wid, city)).x,
                db.get(CityPosition, (wid, city)).y) for city in (cid, recipient))
        # Provider learns the destination through ordinary physical scouting.
        # Recipient independently needs its own legitimate provider contact.
        fund(provider, wid, {'food': 20000, 'fuel': 20000})
        sent = command(provider, f'/{wid}/missions/scout',
            {'army_id': aircraft, 'x': positions[1][0], 'y': positions[1][1]})
        assert sent.status_code == 200, sent.text
        scout = UUID(sent.json()['result']['mission_id'])
        finish(wid, scout)
        # A foreign scout does not reveal its home city. The host pays for its
        # own ground scout and physically travels to the provider and back.
        build(host, wid, 5, 'barracks')
        observer = recruit_army(host, wid, recipient, 5, 'frost_riflemen')
        discovered = command(host, f'/{wid}/missions/scout',
            {'army_id': observer, 'x': positions[0][0], 'y': positions[0][1]})
        assert discovered.status_code == 200, discovered.text
        finish(wid, UUID(discovered.json()['result']['mission_id']))
        assert any(row['city_id'] == str(cid) for row in
            host.get(f'/api/v1/worlds/{wid}/rail/contacts').json())
        grant = command(host, f'/{wid}/reinforcements/permissions',
            {'provider_city_id': str(cid), 'allowed': True})
        assert grant.status_code == 200, grant.text
        permissions = provider.get(f'/api/v1/worlds/{wid}/reinforcements/permissions',
            params={'direction': 'incoming'}).json()
        assert len(permissions) == 1 and permissions[0]['allowed']
        fund(provider, wid, {'food': 20000, 'fuel': 20000})
        params = {'army_id': aircraft, 'recipient_city_id': str(recipient),
            'expected_permission_id': permissions[0]['id'], 'station_seconds': 1800}
        quote = provider.get(f'/api/v1/worlds/{wid}/missions/reinforcement-quote', params=params)
        assert quote.status_code == 200, quote.text
        assert quote.json()['cost']['fuel'] > 0
        key = uuid4()
        body = {**params, 'confirm_risk': True, 'expected_revision': quote.json()['world_revision']}
        launched = command(provider, f'/{wid}/missions/reinforcement', body, key)
        assert launched.status_code == 200, launched.text
        assert command(provider, f'/{wid}/missions/reinforcement', body, key).json() == launched.json()
        mid = UUID(launched.json()['result']['mission_id'])
        with sessions() as db:
            trip = db.get(Mission, mid)
            plan = decode(trip)
            assert plan.fuel_per_hour > 0
            arrival = trip.started_us + sum(plan.durations_us[:plan.turn_index])
        at(wid, arrival)
        with sessions() as db:
            trip, station = db.get(Mission, mid), db.get(ReinforcementStation, (wid, mid))
            assert trip.status == 'outbound' and trip.step == plan.turn_index
            assert station.arrived_us == arrival and station.expires_us == arrival + 1800_000_000
            assert (trip.city_id, str(trip.army_id)) == (cid, aircraft)
            held_stock = dict(trip.supplies)
            rates = stock_state(trip, plan)
        # Early dismissal must charge the real elapsed hold, keep the original
        # expiry and replan a physical return, without charging the full hold.
        departure = arrival + 600_000_000
        at(wid, departure)
        dismissal = command(host, f'/{wid}/reinforcements/{mid}/dismiss', {})
        assert dismissal.status_code == 200, dismissal.text
        at(wid, departure)
        with sessions() as db:
            trip, station = db.get(Mission, mid), db.get(ReinforcementStation, (wid, mid))
            assert trip.status == 'returning' and trip.recall_requested_us is None
            assert station.outcome == 'dismissed' and station.closed_us == departure
            assert station.expires_us == arrival + 1800_000_000
            assert trip.supplies == {resource: held_stock[resource] - rate*600_000_000*FACTOR
                for resource, rate in [('food', rates.food_rate), ('fuel', rates.fuel_rate)]}
        finish(wid, mid)
        assert command(provider, f'/{wid}/missions/reinforcement', body, key).json() == launched.json()
        with sessions() as db:
            trip = db.get(Mission, mid)
            assert trip.status == 'completed' and db.get(Army, UUID(aircraft)).status == 'stationed'
            assert db.get(UnitStack, (wid, UUID(aircraft), 'scout_balloon')).count == 1
            assert db.scalar(select(func.count()).select_from(ReinforcementOrder).where(
                ReinforcementOrder.world_id == wid)) == 1
            reservation = db.execute(select(Ledger.resource, func.sum(Ledger.delta), func.count()).where(
                Ledger.world_id == wid, Ledger.correlation_id == mid,
                Ledger.reason == 'mission_supply_reservation').group_by(Ledger.resource)).all()
            assert {r: (delta, count) for r, delta, count in reservation} == {
                r: (-cost, 1) for r, cost in dispatch_plan(trip).costs.items() if cost}
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == wid, UnitLedger.reason.like('%fixture%'))) == 0
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.world_id == wid, Ledger.reason.like('%fixture%') | Ledger.reason.like('admin%'))) == 0
            assert tuple((db.get(CityPosition, (wid, city)).x, db.get(CityPosition, (wid, city)).y)
                for city in (cid, recipient)) == positions
            assert db.get(WorldClock, wid).game_us >= arrival
        # Reverse-direction road support needs a separate receiving grant;
        # the aircraft host's previous consent is not symmetric authorization.
        reverse = {'army_id': observer, 'recipient_city_id': str(cid),
            'expected_permission_id': permissions[0]['id'], 'station_seconds': 600}
        denied = host.get(f'/api/v1/worlds/{wid}/missions/reinforcement-quote', params=reverse)
        assert denied.status_code == 409 and denied.json()['detail'] == 'reinforcement_permission_required'
        granted = command(provider, f'/{wid}/reinforcements/permissions',
            {'provider_city_id': str(recipient), 'allowed': True})
        assert granted.status_code == 200, granted.text
        incoming = host.get(f'/api/v1/worlds/{wid}/reinforcements/permissions',
            params={'direction': 'incoming'}).json()
        assert len(incoming) == 1 and incoming[0]['id'] != permissions[0]['id']
        reverse['expected_permission_id'] = incoming[0]['id']
        fund(host, wid, {'food': 20000})
        quoted = host.get(f'/api/v1/worlds/{wid}/missions/reinforcement-quote', params=reverse)
        assert quoted.status_code == 200, quoted.text
        assert quoted.json()['cost']['fuel'] == 0
        road = command(host, f'/{wid}/missions/reinforcement', {**reverse, 'confirm_risk': True,
            'expected_revision': quoted.json()['world_revision']})
        assert road.status_code == 200, road.text
        road_id = UUID(road.json()['result']['mission_id'])
        finish(wid, road_id)
        with sessions() as db:
            trip, station = db.get(Mission, road_id), db.get(ReinforcementStation, (wid, road_id))
            assert trip.status == 'completed' and trip.city_id == recipient
            assert station.outcome == 'expired' and station.expires_us-station.arrived_us == 600_000_000
            assert db.get(Army, UUID(observer)).status == 'stationed'
            assert db.get(UnitStack, (wid, UUID(observer), 'frost_riflemen')).count == 1
