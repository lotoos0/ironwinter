"""Paid train support on actually built, separately authorized private tracks.

Only source, seed46 and monotonic clock are fixtures; no resource/unit/contact/
track/position or movement results are granted. Not full source acceptance.
"""
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.cities.models import Ledger
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.reinforcement_models import ReinforcementOrder, ReinforcementStation
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.military.models import Army, UnitLedger, UnitStack
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_rail_intercity import fund, paid_railway
from tests.test_rail_permissions import consent


def test_paid_train_support_needs_independent_track_rights_then_expires_and_returns_physically():
    data = load_catalog('commander-capture-1').model_dump(exclude_unset=True)
    data['version'] = 'reinforcement-paid-rail-fixture'
    data['reinforcement'] = {'algorithm': 'reinforcement-1', 'maximum_active_grants': 32,
        'maximum_active_orders': 16, 'maximum_station_seconds': 3600}
    with player(admin=True) as operator, player() as provider, player() as host:
        with patch('app.worlds.service.load_catalog', return_value=Catalog.model_validate(data)):
            wid, cid, recipient, train, route = paid_railway(operator, provider, host,
                ruleset='commander-capture-1')
        grant = command(host, f'/{wid}/reinforcements/permissions',
            {'provider_city_id': str(cid), 'allowed': True})
        assert grant.status_code == 200, grant.text
        permissions = provider.get(f'/api/v1/worlds/{wid}/reinforcements/permissions',
            params={'direction': 'incoming'}).json()
        assert len(permissions) == 1 and permissions[0]['allowed']
        params = {'army_id': train, 'recipient_city_id': str(recipient),
            'expected_permission_id': permissions[0]['id'], 'station_seconds': 600}
        denied = provider.get(f'/api/v1/worlds/{wid}/missions/reinforcement-quote', params=params)
        assert denied.status_code == 409 and denied.json()['detail'] == 'rail_requires_tracks'
        with sessions() as db:
            assert db.get(Army, UUID(train)).status == 'stationed'
            assert db.scalar(select(func.count()).select_from(ReinforcementOrder).where(
                ReinforcementOrder.world_id == wid)) == 0
        assert consent(host, wid, cid).status_code == 200
        fund(provider, wid, {'food': 20000, 'fuel': 20000})
        quoted = provider.get(f'/api/v1/worlds/{wid}/missions/reinforcement-quote', params=params)
        assert quoted.status_code == 200, quoted.text
        body = {**params, 'confirm_risk': True, 'expected_revision': quoted.json()['world_revision']}
        key = uuid4()
        sent = command(provider, f'/{wid}/missions/reinforcement', body, key)
        assert sent.status_code == 200, sent.text
        assert command(provider, f'/{wid}/missions/reinforcement', body, key).json() == sent.json()
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            trip = db.get(Mission, mid)
            plan = decode(trip)
            assert plan.algorithm == 'rail-travel-1'
            assert plan.points[:plan.turn_index+1] == route
            arrival = trip.started_us + sum(plan.durations_us[:plan.turn_index])
        at(wid, arrival)
        with sessions() as db:
            assert db.get(Mission, mid).step == plan.turn_index
            station = db.get(ReinforcementStation, (wid, mid))
            assert station.arrived_us == arrival and station.closed_us is None
        at(wid, arrival+600_000_000)
        with sessions() as db:
            trip, station = db.get(Mission, mid), db.get(ReinforcementStation, (wid, mid))
            assert trip.status == 'returning' and trip.recall_requested_us is None
            assert station.outcome == 'expired' and station.closed_us == station.expires_us == arrival+600_000_000
            assert decode(trip).points[-1] == route[0]
        finish(wid, mid)
        assert command(provider, f'/{wid}/missions/reinforcement', body, key).json() == sent.json()
        with sessions() as db:
            assert db.get(Mission, mid).status == 'completed'
            assert db.get(Army, UUID(train)).status == 'stationed'
            assert db.get(UnitStack, (wid, UUID(train), 'freight_train')).count == 1
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == wid, UnitLedger.reason.like('%fixture%'))) == 0
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.world_id == wid, Ledger.reason.like('%fixture%') | Ledger.reason.like('admin%'))) == 0
