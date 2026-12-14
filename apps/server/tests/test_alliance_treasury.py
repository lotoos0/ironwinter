"""Credit conservation across real HTTP commands and transaction failure."""
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError

from app.cities.models import Balance, Ledger
from app.database import sessions
from app.diplomacy.alliance_models import TreasuryEntry
from app.economy.persistence import load_state
from tests.test_alliance_service import alliance_catalog
from tests.test_city import command, player
from tests.test_relations_api import discover, setup


def test_treasury_conservation_privacy_and_disband():
    with player(admin=True) as operator, player() as leader, player() as peer, player() as other:
        with alliance_catalog():
            wid, (a, b, c) = setup(operator, leader, peer, other)
        root = f'/{wid}/alliances'
        path = root + '/treasury'
        url = '/api/v1/worlds' + path
        aid = command(leader, root, {'name': 'Northern Union'}).json()['result']['alliance_id']

        def act(client, revision, action, **kwargs):
            return command(client, root + '/actions', {'alliance_id': aid, 'action': action,
                'expected_alliance_revision': revision, **kwargs})

        def credits():
            with sessions() as db:
                return db.scalar(select(Balance.amount).where(Balance.city_id == b, Balance.resource == 'credits'))

        discover(wid, leader, b)
        assert act(leader, 1, 'invite', target_id=str(b)).status_code == 200
        offer, = peer.get('/api/v1/worlds' + root).json()['incoming']
        assert act(peer, 2, 'accept', invitation_id=offer['invitation_id']).status_code == 200
        initial = credits()
        body = dict(alliance_id=aid, action='deposit', city_id=str(b), amount_milli=100,
                    expected_alliance_revision=3, expected_treasury_revision=0)
        assert other.get(url).status_code == 404
        assert command(other, path, body).status_code == 404
        assert command(leader, path, body).status_code == 403
        assert command(peer, path, dict(body, amount_milli=True)).status_code == 422
        assert command(peer, path, dict(body, amount_milli=initial+1)).status_code == 409
        key = uuid4()
        with patch('app.diplomacy.treasury.notify', side_effect=RuntimeError('after flush')):
            with pytest.raises(RuntimeError, match='after flush'):
                command(peer, path, body, key)
        assert credits() == initial and peer.get(url).json()['history'] == []
        paid = command(peer, path, body, key)
        assert paid.status_code == 200, paid.text
        assert command(peer, path, body, key).json() == paid.json()
        assert credits() == initial - 100
        assert command(peer, path, body).status_code == 409
        payout = dict(body, action='payout', expected_treasury_revision=paid.json()['result']['treasury_revision'],
                      amount_milli=75)
        assert command(peer, path, payout).status_code == 403
        assert command(leader, path, dict(payout, city_id=str(c))).status_code == 404
        assert command(leader, path, dict(payout, amount_milli=101)).status_code == 409

        def full_storage(*args):
            state = load_state(*args)
            state.plan.capacities['credits'] = state.total('credits')
            return state

        with patch('app.diplomacy.treasury.load_state', side_effect=full_storage):
            assert command(leader, path, payout).json()['detail'] == 'treasury_capacity'
        assert credits() == initial - 100
        assert command(leader, path, payout).status_code == 200
        assert credits() == initial - 25
        page = peer.get(url + '?limit=1').json()
        item, = page['history']
        assert page['balance_milli'] == 25 and page['has_more']
        assert item['delta_milli'] == -75 and item['actor_name'] == 'Treaty Author'
        earlier = leader.get(url + '?before=' + str(item['revision'])).json()
        assert earlier['balance_milli'] == 25 and earlier['history'][0]['delta_milli'] == 100
        with sessions() as db:
            rows = db.execute(select(TreasuryEntry, Ledger).join(Ledger, Ledger.id == TreasuryEntry.ledger_id)
                              .where(TreasuryEntry.world_id == wid)).all()
            assert len(rows) == 2 and all(t.delta == -entry.delta for t, entry in rows)
            lid = rows[0][1].id
        for stmt in (update(TreasuryEntry).where(TreasuryEntry.world_id == wid).values(balance=1),
                     update(Ledger).where(Ledger.id == lid).values(delta=1)):
            with pytest.raises(DBAPIError), sessions.begin() as db:
                db.execute(stmt)
        assert act(peer, 3, 'leave').status_code == 200
        assert peer.get(url).status_code == 404
        assert act(leader, 4, 'disband').json()['detail'] == 'treasury_not_empty'
        final = dict(payout, expected_alliance_revision=4, city_id=str(a),
                     expected_treasury_revision=page['revision'], amount_milli=25)
        assert command(leader, path, final).status_code == 200
        assert act(leader, 4, 'disband').status_code == 200
