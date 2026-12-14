"""Credit conservation across real HTTP commands and transaction failure."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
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


def test_concurrent_treasury_payouts_and_identical_retries():
    with player(admin=True) as operator, player() as leader, player() as peer:
        with alliance_catalog():
            wid, (a, b) = setup(operator, leader, peer)
        root = f'/{wid}/alliances'
        path = root + '/treasury'
        url = '/api/v1/worlds' + path
        aid = command(leader, root, {'name': 'Northern Union'}).json()['result']['alliance_id']
        discover(wid, leader, b)
        assert command(leader, root + '/actions', dict(alliance_id=aid, action='invite',
            target_id=str(b), expected_alliance_revision=1)).status_code == 200
        offer, = peer.get('/api/v1/worlds' + root).json()['incoming']
        assert command(peer, root + '/actions', dict(alliance_id=aid, action='accept',
            invitation_id=offer['invitation_id'], expected_alliance_revision=2)).status_code == 200

        def total():
            with sessions() as db:
                return sum(db.scalars(select(Balance.amount).where(Balance.world_id == wid,
                    Balance.resource == 'credits')))

        def race(requests):
            barrier = Barrier(2)

            def submit(args):
                client, body, key = args
                barrier.wait(timeout=10)
                return command(client, path, body, key)

            with ThreadPoolExecutor(max_workers=2) as pool:
                return list(pool.map(submit, requests))

        initial = total()
        deposit = dict(alliance_id=aid, action='deposit', city_id=str(b), amount_milli=100,
                       expected_alliance_revision=3, expected_treasury_revision=0)
        first, replay = race([(peer, deposit, uuid4())] * 2)
        assert first.status_code == replay.status_code == 200 and first.json() == replay.json()
        assert total() == initial - 100
        payout = dict(deposit, action='payout', expected_treasury_revision=first.json()['result']['treasury_revision'])
        results = race([(leader, dict(payout, city_id=str(cid)), uuid4()) for cid in (a, b)])
        assert sorted(r.status_code for r in results) == [200, 409]
        assert next(r for r in results if r.status_code == 409).json()['detail'] == 'treasury_conflict'
        assert total() == initial
        current = leader.get(url).json()
        assert current['balance_milli'] == 0 and len(current['history']) == 2
        # Two different account locks must still serialize through the world lock.
        pair = [(client, dict(deposit, city_id=str(cid), expected_treasury_revision=current['revision']), uuid4())
                for client, cid in ((leader, a), (peer, b))]
        assert sorted(r.status_code for r in race(pair)) == [200, 409]
        final = peer.get(url).json()
        assert final['balance_milli'] == 100 and len(final['history']) == 3
        assert total() + final['balance_milli'] == initial
