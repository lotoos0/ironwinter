"""Real Redis fan-out with isolated catalog, time and contact fixtures."""
from contextlib import ExitStack
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.cities.models import City
from app.database import sessions
from app.main import app
from app.security import origin
from tests.test_alliance_service import alliance_catalog
from tests.test_city import command, player
from tests.test_relations_api import discover, setup


def live(client, wid, channel='global', site=origin):
    url = origin.replace('http', 'ws', 1) + f'/api/v1/worlds/{wid}/chat/live?channel={channel}'
    return client.websocket_connect(url, headers={'origin': site})


def receive(socket, sequence):
    for _ in range(12):
        data = socket.receive_json()
        if data['type'] == 'sync':
            assert data == {'type': 'sync', 'sequence': sequence}
            return
        assert data == {'type': 'heartbeat', 'sequence': sequence-1}
    raise AssertionError('No socket update')


def test_regional_fanout_isolated_by_world_and_region_with_reconnect():
    with player(admin=True) as gm, player() as first, player() as peer, player() as outsider:
        with alliance_catalog():
            wid, (a, b, c) = setup(gm, first, peer, outsider)
            other, (_, d) = setup(gm, first, peer)
        with sessions.begin() as db:
            for city_id, region in [(a, 0), (b, 0), (c, 1), (d, 0)]:
                db.get_one(City, city_id).region = region
        path = f'/{wid}/chat'
        with patch('app.communication.live.HEARTBEAT', 0.3), ExitStack() as stack:
            tabs = [stack.enter_context(live(peer, wid, 'regional')) for _ in range(8)]
            same_world = stack.enter_context(live(outsider, wid, 'regional'))
            same_region = stack.enter_context(live(peer, other, 'regional'))
            for socket in [*tabs, same_world, same_region]:
                receive(socket, 0)
            assert command(first, path, dict(channel='regional', body='First bulletin')).is_success
            for socket in tabs:
                receive(socket, 1)
            for socket in (same_world, same_region):
                assert socket.receive_json() == {'type': 'heartbeat', 'sequence': 0}
        assert command(first, path, dict(channel='regional', body='While disconnected')).is_success
        with live(peer, wid, 'regional') as socket:
            receive(socket, 0)
            response = peer.get('/api/v1/worlds' + path + '?channel=regional')
            assert [row['body'] for row in response.json()] == ['While disconnected', 'First bulletin']
            socket.send_json({'type': 'send', 'body': 'Wrong transport'})
            with pytest.raises(WebSocketDisconnect) as closed:
                socket.receive_json()
            assert closed.value.code == 1008


def test_scope_reconnect_missed_publication_and_revocation():
    with player(admin=True) as gm, player() as first, player() as peer, player() as observer:
        with alliance_catalog():
            wid, (a, b, c) = setup(gm, first, peer, observer)
        path = f'/{wid}/chat'
        with TestClient(app, base_url=origin) as anonymous:
            for connection in [live(anonymous, wid), live(gm, wid), live(first, uuid4()),
                               live(first, wid, site='https://invalid.example'), live(peer, wid, 'alliance')]:
                with pytest.raises(WebSocketDisconnect), connection:
                    pytest.fail('Unauthorized subscription accepted')
        with patch('app.communication.live.HEARTBEAT', 0.3), live(peer, wid) as socket:
            receive(socket, 0)
            sent = command(first, path, dict(channel='global', body='Visible'))
            assert sent.status_code == 200
            receive(socket, 1)
            assert command(peer, path+'/filters', dict(other_id=str(a), mode='mute')).status_code == 200
            receive(socket, 2)
            assert command(first, path, dict(channel='global', body='Muted')).status_code == 200
            assert socket.receive_json() == {'type': 'heartbeat', 'sequence': 2}
            with patch('app.communication.live.publish'):
                assert command(observer, path, dict(channel='global', body='Reconcile')).status_code == 200
            receive(socket, 3)
        with patch('app.communication.live.HEARTBEAT', 0.3), live(peer, wid) as socket:
            receive(socket, 0)
            assert [r['body'] for r in peer.get('/api/v1/worlds'+path+'?channel=global').json()] == ['Reconcile']
            assert peer.post('/api/v1/auth/logout').is_success
            with pytest.raises(WebSocketDisconnect) as closed:
                for _ in range(5):
                    socket.receive_json()
            assert closed.value.code == 4401


def test_private_and_alliance_wakes_never_share_payloads():
    with player(admin=True) as gm, player() as first, player() as peer, player() as outsider:
        with alliance_catalog():
            wid, (a, b, c) = setup(gm, first, peer, outsider)
        discover(wid, first, b)
        path = f'/{wid}/chat'
        with patch('app.communication.live.HEARTBEAT', 0.4), live(peer, wid, 'private') as inbox, \
                live(outsider, wid, 'private') as unrelated:
            receive(inbox, 0)
            receive(unrelated, 0)
            sent = command(first, path, dict(channel='private', recipient_id=str(b), body='Secret'))
            assert sent.status_code == 200
            receive(inbox, 1)
            assert unrelated.receive_json() == {'type': 'heartbeat', 'sequence': 0}
            assert command(peer, path+'/reports', dict(message_id=sent.json()['result']['message_id'],
                                                       category='spam')).status_code == 200
            assert command(gm, path+'/moderation', dict(message_id=sent.json()['result']['message_id'],
                decision='hide', reason='Reported private message')).status_code == 200
            receive(inbox, 2)
        root = f'/{wid}/alliances'
        aid = command(first, root, {'name': 'Ice League'}).json()['result']['alliance_id']
        assert command(first, root + '/actions', dict(alliance_id=aid, action='invite',
            target_id=str(b), expected_alliance_revision=1)).status_code == 200
        offer, = peer.get('/api/v1/worlds' + root).json()['incoming']
        assert command(peer, root + '/actions', dict(alliance_id=aid, action='accept',
            invitation_id=offer['invitation_id'], expected_alliance_revision=2)).status_code == 200
        with patch('app.communication.live.HEARTBEAT', 0.3), live(peer, wid, 'alliance') as socket:
            receive(socket, 0)
            assert command(first, path, dict(channel='alliance', body='Plan', alliance_id=aid)).status_code == 200
            receive(socket, 1)
            assert command(peer, root+'/actions', dict(alliance_id=aid, action='leave',
                expected_alliance_revision=3)).status_code == 200
            with pytest.raises(WebSocketDisconnect) as closed:
                for _ in range(5):
                    socket.receive_json()
            assert closed.value.code == 4403
