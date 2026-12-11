"""Actual blocked support callbacks; source/force/geometry/damage/clock fixtures.

Paid normal-mode progression is covered separately. No movement/return outcome
is mocked; cleanup repairs the explicit damaged edge and finishes real events.
"""
from unittest.mock import patch
from uuid import UUID

import pytest

from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.reinforcement_models import ReinforcementStation
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_rail_disruption import damage
from tests.test_rail_permissions import consent
from tests.test_rail_shipments import setup
from tests.test_rail_work import catalog as rail_catalog


@pytest.mark.parametrize('action', ['dismiss', 'revoke', 'repair'])
@pytest.mark.parametrize('edge', [0, 1], ids=['source', 'after-one-leg'])
def test_blocked_support_rechecks_recipient_rights_at_retry_and_returns_from_actual_tile(action, edge):
    data = load_catalog('commander-capture-1').model_dump(exclude_unset=True)
    rail = rail_catalog().model_dump(exclude_unset=True)
    data['version'] = 'reinforcement-rail-disruption-fixture'
    data['buildings']['railway_station'] = rail['buildings']['railway_station']
    data['rail'] = rail['rail']
    data['reinforcement'] = {'algorithm': 'reinforcement-1', 'maximum_active_grants': 32,
        'maximum_active_orders': 16, 'maximum_station_seconds': 3600}
    with player() as provider, player() as host:
        with patch('tests.test_rail_permissions.catalog', return_value=Catalog.model_validate(data)):
            wid, cid, recipient, army, _, points = setup(provider, host)
        assert consent(host, wid, cid).status_code == 200
        granted = command(host, f'/{wid}/reinforcements/permissions',
            {'provider_city_id': str(cid), 'allowed': True})
        assert granted.status_code == 200, granted.text
        permits = provider.get(f'/api/v1/worlds/{wid}/reinforcements/permissions',
            params={'direction': 'incoming'}).json()
        sent = command(provider, f'/{wid}/missions/reinforcement', {'army_id': str(army),
            'recipient_city_id': str(recipient), 'expected_permission_id': permits[0]['id'],
            'station_seconds': 600, 'confirm_risk': True})
        assert sent.status_code == 200, sent.text
        mid = UUID(sent.json()['result']['mission_id'])
        damage(wid, cid if edge == 0 else recipient, points[edge], points[edge+1], 0)
        try:
            with sessions() as db:
                trip = db.get(Mission, mid)
                boundary = trip.started_us + sum(decode(trip).durations_us[:edge+1])
            at(wid, boundary)
            with sessions() as db:
                trip = db.get(Mission, mid)
                assert trip.step == edge and 'rail_wait_since_us' in trip.operation
                retry = trip.due_us
            if action == 'repair':
                damage(wid, cid if edge == 0 else recipient, points[edge], points[edge+1], 1000)
            else:
                path = f'/{wid}/reinforcements/{mid}/dismiss' if action == 'dismiss' else f'/{wid}/reinforcements/permissions'
                body = {} if action == 'dismiss' else {'provider_city_id': str(cid), 'allowed': False}
                response = command(host, path, body)
                assert response.status_code == 200, response.text
            at(wid, retry)
            with sessions() as db:
                trip, station = db.get(Mission, mid), db.get(ReinforcementStation, (wid, mid))
                assert trip.recall_requested_us is None
                if action == 'repair':
                    assert station.outcome is None and station.arrived_us is None
                    assert trip.status == 'outbound' and trip.step == edge
                    assert trip.due_us > retry and 'rail_wait_since_us' not in trip.operation
                else:
                    assert station.outcome == ('dismissed' if action == 'dismiss' else 'blocked')
                    assert station.closed_us == retry and station.arrived_us is None
                    assert trip.status == ('completed' if edge == 0 else 'returning')
                    assert decode(trip).points == tuple(reversed(points[:edge+1]))
        finally:
            damage(wid, cid if edge == 0 else recipient, points[edge], points[edge+1], 1000)
            finish(wid, mid)
