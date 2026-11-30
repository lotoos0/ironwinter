"""Ordinary HTTP rail work, private network/history and transactional failures."""
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.cities.models import Ledger
from app.database import sessions
from app.exploration.models import CityPosition
from app.exploration.service import observe
from app.cities.models import City
from app.economy.models import EconomyCheckpoint
from app.logistics.models import RailTrack
from app.main import app
from app.security import origin
from app.worlds.models import WorldClock
from tests.test_city import command, player
from tests.test_market_api import tick
from tests.test_rail_permissions import consent, setup


def path(wid, cid):
    with sessions() as db:
        home = db.get(CityPosition, (wid, cid))
        dx = 1 if home.x < 128 else -1
        return [{'x': home.x + i * dx, 'y': home.y} for i in range(3)]


def read(client, wid, suffix):
    response = client.get(f'/api/v1/worlds/{wid}/rail/{suffix}')
    assert response.status_code == 200, response.text
    return response.json()


def test_ordinary_paid_build_replay_private_network_repair_and_retained_cancelled_history():
    with player() as owner, player() as peer, player() as stranger:
        wid, (oid, pid, sid) = setup(owner, peer, stranger)
        body = {'plot': 2, 'points': path(wid, oid)}
        with sessions() as db:
            checkpoint = db.get(EconomyCheckpoint, (wid, oid))
            before = (checkpoint.settled_us, checkpoint.payload, db.get(WorldClock, wid).revision)
        quoted = owner.post(f'/api/v1/worlds/{wid}/rail/build-quote', json=body)
        assert quoted.status_code == 200, quoted.text
        assert quoted.json()['cost'] == {'steel': 20000, 'components': 2000}
        assert quoted.json()['base_work_us'] == 1200 * 1000000
        assert quoted.json()['affordable'] is True and quoted.json()['edge_count'] == 2
        with sessions() as db:
            checkpoint = db.get(EconomyCheckpoint, (wid, oid))
            assert (checkpoint.settled_us, checkpoint.payload, db.get(WorldClock, wid).revision) == before
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'rail_work_reserved')) == 0
        key = uuid4()
        started = command(owner, f'/{wid}/rail/build', body, key)
        assert started.status_code == 200, started.text
        assert command(owner, f'/{wid}/rail/build', body, key).json() == started.json()
        jid = UUID(started.json()['result']['job_id'])
        own = read(owner, wid, 'tracks')
        assert len(own) == 2 and all(t['owned'] and t['job_id'] == str(jid) for t in own)
        assert not read(peer, wid, 'tracks?scope=network')
        assert consent(owner, wid, pid).status_code == 200
        assert not read(peer, wid, 'tracks?scope=network')  # Unbuilt reservations stay private.
        assert not read(peer, wid, 'history')
        tick(wid, 1800)
        foreign = read(peer, wid, 'tracks?scope=network')
        assert len(foreign) == 2 and all(not t['owned'] and t['job_id'] is None for t in foreign)
        assert not read(stranger, wid, 'tracks?scope=network')
        assert len(read(peer, wid, 'tracks?scope=network&limit=1&offset=1')) == 1
        with sessions.begin() as db:
            track = db.get(RailTrack, UUID(own[0]['id']))
            track.condition = 400  # Explicit condition boundary; no public damage endpoint.
        repair_quote = owner.post(f'/api/v1/worlds/{wid}/rail/repair-quote',
            json={'plot': 2, 'track_ids': [own[0]['id']]})
        assert repair_quote.status_code == 200, repair_quote.text
        assert repair_quote.json()['cost'] == {'steel': 1500, 'components': 150}
        assert repair_quote.json()['base_work_us'] == 360 * 1000000
        assert peer.post(f'/api/v1/worlds/{wid}/rail/repair-quote',
            json={'plot': 2, 'track_ids': [own[0]['id']]}).status_code == 404
        repaired = command(owner, f'/{wid}/rail/repair', {'plot': 2, 'track_ids': [own[0]['id']]})
        assert repaired.status_code == 200, repaired.text
        assert command(peer, f'/{wid}/rail/repair', {'plot': 2, 'track_ids': [own[0]['id']]}).status_code == 404
        tick(wid, 1200)
        history = read(owner, wid, 'history')
        assert len(history) == 2 and all(j['status'] == 'completed' and j['provenance_available'] for j in history)
        assert history[0]['edges'][0]['condition_before'] == 400
        assert history[0]['cost'] == {'steel': 1500, 'components': 150}
        assert consent(owner, wid, pid, allowed=False).status_code == 200
        assert not read(peer, wid, 'tracks?scope=network')
        extended = body['points'][1:] + [{'x': body['points'][-1]['x'] +
            (body['points'][1]['x'] - body['points'][0]['x']), 'y': body['points'][-1]['y']}]
        # Reserve only the new edge, connected through the existing network.
        built = command(owner, f'/{wid}/rail/build', {'plot': 2, 'points': extended[-2:]})
        assert built.status_code == 200, built.text
        cancelled_id = built.json()['result']['job_id']
        assert command(owner, f'/{wid}/jobs/{cancelled_id}/cancel', {}).status_code == 200
        assert len(read(owner, wid, 'tracks')) == 2
        assert read(owner, wid, 'history')[0]['status'] == 'cancelled'
        with sessions() as db:
            assert db.scalar(select(func.sum(Ledger.delta)).where(Ledger.correlation_id == jid,
                Ledger.resource == 'steel')) == -20000


def test_forged_invalid_paths_and_notification_failure_reserve_nothing():
    with player() as owner, player() as peer:
        wid, (oid, _) = setup(owner, peer)
        points = path(wid, oid)
        for body in [
            {'plot': True, 'points': points},
            {'plot': 2, 'points': points, 'cost': {}},
            {'plot': 2, 'points': [points[0], points[0]]},
            {'plot': 2, 'points': [points[0], points[2]]},
            {'plot': 2, 'points': [{'x': True, 'y': 0}, points[1]]},
        ]:
            assert command(owner, f'/{wid}/rail/build', body).status_code == 422
        assert owner.get(f'/api/v1/worlds/{wid}/rail/tracks?limit=201').status_code == 422
        assert owner.get(f'/api/v1/worlds/{wid}/rail/history?offset=-1').status_code == 422
        with patch('app.logistics.application.notify', side_effect=RuntimeError('rail notification failure')):
            with pytest.raises(RuntimeError, match='rail notification failure'):
                command(owner, f'/{wid}/rail/build', {'plot': 2, 'points': points})
        assert not read(owner, wid, 'tracks') and not read(owner, wid, 'history')
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'rail_work_reserved')) == 0
        assert command(owner, f'/{wid}/rail/build', {'plot': 2, 'points': points}).status_code == 200


def test_new_rail_addresses_enforce_session_membership_csrf_and_revision():
    with player() as owner, player() as peer, player() as outsider, TestClient(app, base_url=origin) as anonymous:
        wid, (oid, _) = setup(owner, peer)
        body = {'plot': 2, 'points': path(wid, oid)}
        for suffix in ['', 'tracks', 'history', 'contacts']:
            url = f'/api/v1/worlds/{wid}/rail/{suffix}'
            assert anonymous.get(url).status_code == 401
            assert outsider.get(url).status_code == 404
        assert command(anonymous, f'/{wid}/rail/build', body).status_code in {401, 403}
        assert command(outsider, f'/{wid}/rail/build', body).status_code == 404
        csrf = owner.headers.pop('x-csrf-token')
        assert command(owner, f'/{wid}/rail/build', body).status_code == 403
        owner.headers['x-csrf-token'] = csrf
        assert command(owner, f'/{wid}/rail/build', {**body, 'expected_revision': 10**9}).status_code == 409
        assert not read(owner, wid, 'tracks') and not read(owner, wid, 'history')


def test_rail_overview_is_read_only_and_contacts_remain_remembered_private_intelligence():
    with player() as owner, player() as peer:
        wid, (oid, pid) = setup(owner, peer)
        with sessions() as db:
            state = db.get(EconomyCheckpoint, (wid, oid))
            before = (state.settled_us, state.payload, db.get(WorldClock, wid).revision)
            peer_position = db.get(CityPosition, (wid, pid))
            point = (peer_position.x, peer_position.y)
            owner_account = db.get(City, oid).account_id
        assert not read(owner, wid, 'contacts')
        overview = read(owner, wid, '')
        assert overview['rules']['facility'] == 'railway_station'
        assert 'home' in overview and 'clock' in overview
        with sessions.begin() as db:
            state = db.get(EconomyCheckpoint, (wid, oid))
            assert (state.settled_us, state.payload, db.get(WorldClock, wid).revision) == before
            from app.worlds.models import World
            observe(db, db.get(World, wid), owner_account, {point}, db.get(WorldClock, wid).game_us)
            db.get(City, pid).name = 'Private changed name'
        contacts = read(owner, wid, 'contacts')
        assert len(contacts) == 1 and contacts[0]['city_id'] == str(pid)
        assert contacts[0]['name'] == 'Rail Guest'  # Remembered snapshot, not fresh foreign data.
        assert set(contacts[0]) == {'city_id', 'name', 'faction'}
        assert not read(peer, wid, 'contacts')
        assert owner.get(f'/api/v1/worlds/{wid}/rail/contacts?limit=51').status_code == 422
