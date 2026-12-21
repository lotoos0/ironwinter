"""Actual ordinary-player treaty lifecycle; source/discovery boundaries are explicit."""
import copy
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.models import RelationEvent
from app.exploration.models import CityPosition
from app.exploration.service import observe
from app.main import app
from app.security import origin
from app.worlds.models import World, WorldClock
from tests.test_city import admin_command, command, player


def setup(operator, owner, peer, third=None, *, cap=16, ruleset='diplomacy-1', speed=1,
          factions=('foundry', 'foundry', 'foundry')):
    data = load_catalog(ruleset).model_dump(exclude_unset=True)
    data['diplomacy']['maximum_pending_proposals'] = cap
    # Default authored policy uses actual API selection. Only quota boundaries
    # inject reduced limits; no source override is needed for normal gameplay.
    override = patch('app.worlds.service.load_catalog', return_value=Catalog.model_validate(data)) if cap != 16 else nullcontext()
    with override:
        response = admin_command(operator, '/worlds', {'name': 'Diplomacy source boundary', 'mode': 'public',
            'ruleset': ruleset, 'speed': speed, 'reason': 'Isolated diplomatic transaction acceptance'})
    assert response.status_code == 201, response.text
    wid = UUID(response.json()['world_id'])
    return wid, join_parties(wid, owner, peer, third, factions)


def join_parties(wid, owner, peer, third, factions):
    with sessions.begin() as db:
        db.get_one(World, wid, with_for_update=True)
        db.get(WorldClock, wid).paused = True
        db.get(WorldClock, wid).game_us = 0
    ids = []
    for index, (client, name) in enumerate([(owner, 'Treaty Author'), (peer, 'Treaty Receiver'), (third, 'Unrelated City')]):
        if client is None:
            continue
        joined = command(client, f'/{wid}/join', {'city_name': name, 'faction': factions[index]})
        assert joined.status_code == 200, joined.text
        ids.append(UUID(joined.json()['result']['city_id']))
    return ids


def discover(wid, client, target):
    # Explicit remembered-intelligence boundary, not a normal scouting claim.
    with sessions.begin() as db:
        world = db.get(World, wid)
        position = db.get(CityPosition, (wid, target))
        from app.cities.models import City
        from app.models import Account
        email = client.get('/api/v1/auth/session').json()['email']
        actor = db.scalar(select(Account.id).where(Account.email == email))
        assert db.scalar(select(City.id).where(City.world_id == wid, City.account_id == actor))
        observe(db, world, actor, {(position.x, position.y)}, db.get(WorldClock, wid).game_us)


def act(client, wid, other, action, revision, **kwargs):
    key = kwargs.pop('key', None)
    return command(client, f'/{wid}/diplomacy/relations', {'other_city_id': str(other),
        'action': action, 'expected_pair_revision': revision, **kwargs}, key)


def listing(client, wid, other=None):
    return client.get(f'/api/v1/worlds/{wid}/diplomacy/relations'+(f'?other_city_id={other}' if other else ''))


def test_real_bilateral_proposal_peace_war_and_once_only_forfeiture_are_private_and_durable():
    with player(admin=True) as operator, player() as owner, player() as peer, player() as third:
        wid, (a, b, c) = setup(operator, owner, peer, third)
        city = owner.get(f'/api/v1/worlds/{wid}/city').json()
        assert city['diplomacy_available'] and city['diplomacy_rules'] == load_catalog('diplomacy-1').diplomacy.model_dump()
        assert listing(owner, wid, b).status_code == 404
        assert act(owner, wid, b, 'declare_war', 0).status_code == 404
        discover(wid, owner, b)
        assert listing(owner, wid, b).json()[0]['pair_revision'] == 0
        key = uuid4()
        sent = act(owner, wid, b, 'propose', 0, relation='non_aggression', key=key)
        assert sent.status_code == 200, sent.text
        assert act(owner, wid, b, 'propose', 0, relation='non_aggression', key=key).json() == sent.json()
        state = sent.json()['result']['relation']
        pid = state['proposal']['id']
        assert state['relation'] == 'neutral' and state['pair_revision'] == 1
        assert set(listing(peer, wid).json()[0]) == {'other_city_id', 'other_city_name', 'relation', 'pair_revision', 'proposal'}
        assert listing(third, wid).json() == [] and listing(third, wid, a).status_code == 404
        assert act(owner, wid, b, 'accept', 1, proposal_id=pid).status_code == 409
        assert act(peer, wid, a, 'accept', 0, proposal_id=pid).status_code == 409
        accepted = act(peer, wid, a, 'accept', 1, proposal_id=pid)
        assert accepted.status_code == 200 and accepted.json()['result']['relation']['relation'] == 'non_aggression'
        assert act(owner, wid, b, 'declare_war', 2).status_code == 409
        assert act(owner, wid, b, 'terminate', 2).status_code == 200
        war_key = uuid4()
        war = act(owner, wid, b, 'declare_war', 3, key=war_key)
        assert war.status_code == 200, war.text
        assert act(owner, wid, b, 'declare_war', 3, key=war_key).json() == war.json()
        path = f'/api/v1/worlds/{wid}/diplomacy/protection'
        assert owner.get(path).json()['forfeited_us'] == 0 and owner.get(path).json()['kind'] is None
        assert peer.get(path).json()['kind'] == 'beginner' and peer.get(path).json()['forfeited_us'] is None
        peace = act(owner, wid, b, 'propose', 4, relation='neutral')
        assert peace.status_code == 200
        pid = peace.json()['result']['relation']['proposal']['id']
        assert act(peer, wid, a, 'accept', 5, proposal_id=pid).status_code == 200
        assert listing(owner, wid, b).json()[0]['relation'] == 'neutral'
        assert owner.get(path).json()['forfeited_us'] == 0  # peace cannot renew grace
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(RelationEvent).where(RelationEvent.world_id == wid)) == 6


def test_accepted_war_and_forfeiture_roll_back_together_before_same_key_retry():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, (a, b) = setup(operator, owner, peer)
        discover(wid, owner, b)
        key = uuid4()
        with patch('app.diplomacy.relations.notify', side_effect=RuntimeError('Forced event interruption')), pytest.raises(RuntimeError):
            act(owner, wid, b, 'declare_war', 0, key=key)
        assert owner.get(f'/api/v1/worlds/{wid}/diplomacy/protection').json()['kind'] == 'beginner'
        assert listing(owner, wid).json() == []
        assert act(owner, wid, b, 'declare_war', 0, key=key).status_code == 200
        assert owner.get(f'/api/v1/worlds/{wid}/diplomacy/protection').json()['kind'] is None


def test_competing_proposals_cannot_exceed_current_outgoing_quota():
    with player(admin=True) as operator, player() as owner, player() as peer, player() as third:
        wid, (a, b, c) = setup(operator, owner, peer, third, cap=1)
        discover(wid, owner, b)
        discover(wid, owner, c)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda target: (target, act(owner, wid, target, 'propose', 0,
                relation='trade_agreement')), [b, c]))
        assert sorted(r.status_code for _, r in results) == [200, 409]
        winner, result = next((target, r) for target, r in results if r.status_code == 200)
        pid = result.json()['result']['relation']['proposal']['id']
        assert act(owner, wid, winner, 'withdraw', 1, proposal_id=pid).status_code == 200
        assert act(owner, wid, c if winner == b else b, 'propose', 0, relation='allied').status_code == 200


def test_http_bounds_authentication_and_native_history_constraints():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, (a, b) = setup(operator, owner, peer)
        discover(wid, owner, b)
        path = f'/api/v1/worlds/{wid}/diplomacy/relations'
        body = {'other_city_id': str(b), 'action': 'declare_war', 'expected_pair_revision': 0}
        with TestClient(app, base_url=origin, headers={'origin': origin}) as anonymous:
            assert anonymous.get(path).status_code == 401
            assert anonymous.post(path, json=body, headers={'Idempotency-Key': str(uuid4())}).status_code == 401
        assert owner.post(path, json=body, headers={'Idempotency-Key': str(uuid4()), 'X-CSRF-Token': 'bad'}).status_code == 403
        assert owner.post(path, json=body, headers={'Idempotency-Key': str(uuid4()), 'Origin': 'https://unrelated.invalid'}).status_code == 403
        assert owner.post(path, json={**body, 'expected_pair_revision': False},
            headers={'Idempotency-Key': str(uuid4())}).status_code == 422
        assert act(owner, wid, a, 'declare_war', 0).status_code == 404
        assert act(owner, wid, uuid4(), 'declare_war', 0).status_code == 404
        assert owner.get(path+'?limit=51').status_code == 422
        assert act(owner, wid, b, 'propose', 0, relation='war').status_code == 422
        assert act(owner, wid, b, 'declare_war', 0).status_code == 200
        for delete in [False, True]:
            with pytest.raises(DBAPIError) as error, sessions.begin() as db:
                row = db.scalar(select(RelationEvent).where(RelationEvent.world_id == wid))
                if delete:
                    db.delete(row)
                else:
                    row.relation = 'neutral'
                db.flush()
            assert 'Diplomatic history is immutable' in str(error.value)
        with pytest.raises(IntegrityError) as error, sessions.begin() as db:
            row = db.scalar(select(RelationEvent).where(RelationEvent.world_id == wid))
            values = {column.name: copy.deepcopy(getattr(row, column.name)) for column in RelationEvent.__table__.columns}
            values.update(id=uuid4(), actor_account_id=uuid4(), pair_revision=100, world_revision=1000000)
            db.add(RelationEvent(**values))
            db.flush()
        assert error.value.orig.sqlstate == '23503'


def test_same_account_world_isolation_and_old_catalog_inactivity():
    with player(admin=True) as operator, player() as owner, player() as peer:
        first, (a, b) = setup(operator, owner, peer)
        second, (c, d) = setup(operator, owner, peer)
        discover(first, owner, b)
        assert act(owner, first, d, 'declare_war', 0).status_code == 404
        assert act(owner, first, b, 'declare_war', 0).status_code == 200
        assert owner.get(f'/api/v1/worlds/{first}/diplomacy/protection').json()['kind'] is None
        other_status = owner.get(f'/api/v1/worlds/{second}/diplomacy/protection').json()
        assert other_status['kind'] == 'beginner' and other_status['forfeited_us'] is None
        assert listing(owner, second).json() == []
        old = admin_command(operator, '/worlds', {'name': 'Retained friendly diplomacy', 'ruleset': 'friendly-supply-1',
            'reason': 'Verify no implicit political activation'}).json()['world_id']
        assert command(owner, f'/{old}/join', {'city_name': 'Legacy political city', 'faction': 'foundry'}).status_code == 200
        assert listing(owner, old).status_code == 409
        assert act(owner, old, b, 'declare_war', 0).status_code == 409
        old_city = owner.get(f'/api/v1/worlds/{old}/city').json()
        assert old_city['diplomacy_available'] is False and old_city['diplomacy_rules'] is None
