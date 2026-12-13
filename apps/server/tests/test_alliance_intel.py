"""Frozen addressed observations with real roster changes and remembered contact fixtures."""
from uuid import uuid4

import pytest
from sqlalchemy.exc import DBAPIError

from app.cities.models import City
from app.database import sessions
from app.diplomacy.alliance_models import SharedObservation
from app.exploration.models import CityPosition, Observation
from tests.test_alliance_service import alliance_catalog
from tests.test_city import command, player
from tests.test_relations_api import discover, setup


@pytest.mark.parametrize('departing', ['sender', 'recipient'])
def test_private_snapshot_is_not_discovery_and_expires_on_either_departure(departing):
    with player(admin=True) as operator, player() as first, player() as second, player() as leader:
        with alliance_catalog():
            wid, (a, b, c) = setup(operator, first, second, leader, ruleset='interception-1')
        path = f'/{wid}/alliances'
        url = '/api/v1/worlds' + path
        aid = command(leader, path, {'name': 'Ice Watch'}).json()['result']['alliance_id']
        for revision, cid, client in [(1, a, first), (3, b, second)]:
            discover(wid, leader, cid)
            invite = command(leader, path + '/actions', {'action': 'invite', 'target_id': str(cid),
                'alliance_id': aid, 'expected_alliance_revision': revision})
            assert invite.status_code == 200
            offer, = client.get(url).json()['incoming']
            accepted = command(client, path + '/actions', {'action': 'accept', 'invitation_id': offer['invitation_id'],
                'alliance_id': aid, 'expected_alliance_revision': revision + 1})
            assert accepted.status_code == 200
        with sessions() as db:
            pos = db.get_one(CityPosition, (wid, c))
            point = {'x': pos.x, 'y': pos.y}
            observer = db.get_one(City, a).account_id
            receiver = db.get_one(City, b).account_id
            assert not db.get(Observation, (wid, receiver, pos.x, pos.y))
        share, revoke = path + '/intel/share', path + '/intel/revoke'
        address = {'alliance_id': aid, 'expected_alliance_revision': 5,
                   'recipient_id': str(b), 'expected_report_revision': 0}
        body = {**address, **point}
        assert command(first, share, body).status_code == 404
        discover(wid, first, c)
        assert command(first, share, {**body, 'terrain': 'ice'}).status_code == 422
        assert command(first, share, {**body, 'recipient_id': str(a)}).status_code == 422
        key = uuid4()
        sent = command(first, share, body, key)
        assert sent.status_code == 200, sent.text
        assert command(first, share, body, key).json() == sent.json()
        revision = sent.json()['result']['report_revision']

        def reports(client):
            return client.get(url).json()['roster']['reports']

        snapshot, = reports(second)
        assert reports(first) == [snapshot] and reports(leader) == []
        assert snapshot['city_name'] == 'Unrelated City'
        assert set(snapshot) == {'x', 'y', 'terrain', 'resource', 'city_name', 'camp_kind', 'outpost_name',
                                 'sender_id', 'recipient_id', 'revision', 'observed_us', 'shared_us'}
        with sessions.begin() as db:
            assert not db.get(Observation, (wid, receiver, point['x'], point['y']))
            source = db.get_one(Observation, (wid, observer, point['x'], point['y']))
            source.payload = {**source.payload, 'city': None}
        assert reports(second) == [snapshot]
        with pytest.raises(DBAPIError, match='Invalid alliance observation'), sessions.begin() as db:
            db.get_one(SharedObservation, (wid, a, b)).terrain = 'forged'
        assert command(first, share, body).status_code == 409
        replaced = command(first, share, {**body, 'expected_report_revision': revision})
        assert replaced.status_code == 200, replaced.text
        assert reports(second)[0]['city_name'] is None
        assert command(first, revoke, {**address, 'expected_report_revision': revision}).status_code == 409
        fresh = {**address, 'expected_report_revision': replaced.json()['result']['report_revision']}
        assert command(leader, revoke, fresh).status_code == 409
        assert command(first, revoke, fresh).status_code == 200
        assert command(first, share, body, key).json() == sent.json()
        assert not reports(second)
        assert command(first, share, body).status_code == 200
        leaving, staying = (first, second) if departing == 'sender' else (second, first)
        assert command(leaving, path + '/actions', {'alliance_id': aid, 'expected_alliance_revision': 5,
            'action': 'leave'}).status_code == 200
        assert not reports(staying)
        with sessions() as db:
            assert db.get(SharedObservation, (wid, a, b)) is None
