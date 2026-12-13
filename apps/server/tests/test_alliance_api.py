"""Real authenticated commands with explicit source and remembered contact fixtures."""
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from app.security import origin
from tests.test_alliance_service import alliance_catalog
from tests.test_city import command, player
from tests.test_relations_api import discover, setup


def test_private_alliance_lifecycle_and_current_role_scope():
    with player(admin=True) as operator, player() as leader, player() as peer, player() as third:
        with alliance_catalog():
            wid, (a, b, c) = setup(operator, leader, peer, third,
                factions=('foundry', 'black_oil', 'iron_rail'))
        path = f'/{wid}/alliances'
        url = '/api/v1/worlds' + path
        assert leader.get(f'/api/v1/worlds/{wid}/city').json()['alliance_available']
        assert operator.get(url).status_code == 404
        assert peer.get(url + '?limit=51').status_code == 422
        body = {'name': 'Northern Union'}
        key = uuid4()
        with TestClient(app, base_url=origin, headers={'origin': origin}) as anonymous:
            assert anonymous.get(url).status_code == 401
            assert anonymous.post(url, json=body, headers={'Idempotency-Key': str(key)}).status_code == 401
        assert leader.post(url, json=body, headers={'Idempotency-Key': str(key), 'X-CSRF-Token': 'bad'}).status_code == 403
        assert leader.post(url, json=body).status_code == 422
        founded = command(leader, path, body, key)
        assert founded.status_code == 200, founded.text
        assert command(leader, path, body, key).json() == founded.json()
        assert command(leader, path, {'name': 'Another'}, key).status_code == 409
        assert command(peer, path, {'name': ' NORTHERN   Union '}).status_code == 409
        aid = founded.json()['result']['alliance_id']

        def act(client, revision, action, **kwargs):
            return command(client, path + '/actions', {'alliance_id': aid, 'action': action,
                'expected_alliance_revision': revision, **kwargs})

        discover(wid, leader, b)
        discover(wid, leader, c)
        assert act(leader, 1, 'invite', target_id=str(b)).status_code == 200
        assert third.get(url).json() == {'maximum_members': 50, 'roster': None, 'incoming': []}
        assert peer.get(url + '?offset=1').json()['incoming'] == []
        view = peer.get(url).json()
        assert view['roster'] is None
        offer, = view['incoming']
        assert offer == {'invitation_id': offer['invitation_id'], 'alliance_id': aid,
            'alliance_name': body['name'], 'alliance_revision': 2, 'other_city_id': str(a),
            'other_city_name': 'Treaty Author'}
        invitation = offer['invitation_id']
        assert act(third, 2, 'accept', invitation_id=invitation).status_code == 404
        assert act(peer, 1, 'accept', invitation_id=invitation).status_code == 409
        assert act(peer, 2, 'accept', invitation_id=invitation).status_code == 200
        assert act(leader, 3, 'invite', target_id=str(c)).status_code == 200
        roster = peer.get(url).json()['roster']
        assert roster['outgoing'] == [] and roster['revision'] == 4
        assert all(set(m) == {'city_id', 'city_name', 'role'} for m in roster['members'])
        assert {m['city_id']: m['role'] for m in roster['members']} == {str(a): 'leader', str(b): 'member'}
        assert act(leader, 4, 'promote', target_id=str(b)).status_code == 200
        assert peer.get(url).json()['roster']['outgoing'] == []
        issued, = leader.get(url).json()['roster']['outgoing']
        assert issued['other_city_id'] == str(c)
        assert act(leader, 5, 'withdraw', invitation_id=issued['invitation_id']).status_code == 200
        discover(wid, peer, c)
        assert act(peer, 6, 'invite', target_id=str(c)).status_code == 200
        assert peer.get(url).json()['roster']['outgoing'] == leader.get(url).json()['roster']['outgoing']
        assert third.get(url).json()['incoming'][0]['other_city_id'] == str(b)
        assert act(leader, 7, 'remove', target_id=str(b)).status_code == 200
        assert peer.get(url).json()['roster'] is None and third.get(url).json()['incoming'] == []
        assert act(peer, 8, 'invite', target_id=str(c)).status_code == 404


def test_retained_world_has_no_alliance_access():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, _ = setup(operator, owner, peer, ruleset='interception-1')
        assert not owner.get(f'/api/v1/worlds/{wid}/city').json()['alliance_available']
        assert owner.get(f'/api/v1/worlds/{wid}/alliances').status_code == 409
        assert command(owner, f'/{wid}/alliances', {'name': 'Inactive'}).status_code == 409
