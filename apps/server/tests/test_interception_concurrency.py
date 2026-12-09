"""Concurrent authenticated paid orders, not just native uniqueness tests."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.cities.models import Ledger
from app.database import sessions
from app.diplomacy.interception_models import InterceptionOrder
from app.diplomacy.models import RelationEvent
from app.main import app
from app.security import origin
from app.simulation.models import Receipt
from tests.test_city import command, player
from tests.test_interception_api import empty_point, public_quote
from tests.test_interception_dispatch import setup
from tests.test_interception_runtime import complete


@pytest.mark.parametrize('mode', ['duplicate', 'payload_conflict', 'world_revision', 'pair_revision'])
def test_simultaneous_actual_dispatch_charges_once_and_serializes_receipt_and_revisions(mode):
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, _, _, actor, body = setup(operator, owner, enemy)
        with sessions() as db:
            body = empty_point(db, wid, body)
        quote = public_quote(owner, wid, body)
        payload = body.model_dump(mode='json')
        if mode != 'pair_revision':
            payload['expected_revision'] = quote['world_revision']
        payloads = [payload, dict(payload)]
        quotes = [quote, quote]
        if mode == 'payload_conflict':
            payloads[1]['patrol_seconds'] = 0
            quotes[1] = public_quote(owner, wid, body.model_copy(update={'patrol_seconds': 0}))
        keys = [uuid4(), uuid4()]
        if mode in {'duplicate', 'payload_conflict'}:
            keys[1] = keys[0]
        headers, cookies = dict(owner.headers), dict(owner.cookies)
        ready = Barrier(2)

        def send(index):
            with TestClient(app, base_url=origin, headers=headers, cookies=cookies) as tab:
                ready.wait(timeout=10)
                return command(tab, f'/{wid}/missions/interception', payloads[index], keys[index])

        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(send, index) for index in range(2)]
            responses = [future.result(timeout=30) for future in pending]
        assert sorted(r.status_code for r in responses) == ([200, 200] if mode == 'duplicate' else [200, 409]), [r.text for r in responses]
        accepted = next(response for response in responses if response.status_code == 200)
        winner = next(i for i, response in enumerate(responses) if response.status_code == 200)
        if mode == 'duplicate':
            assert responses[0].json() == responses[1].json()
        else:
            rejected = next(response for response in responses if response.status_code == 409)
            assert rejected.json()['detail'] == {'world_revision': 'revision_conflict',
                'pair_revision': 'diplomatic_state_conflict', 'payload_conflict': 'idempotency_conflict'}[mode]
        mid = UUID(accepted.json()['result']['mission_id'])
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(InterceptionOrder).where(InterceptionOrder.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(RelationEvent).where(
                RelationEvent.world_id == wid, RelationEvent.action == 'hostile_dispatch')) == 1
            assert db.scalar(select(func.count()).select_from(Receipt).where(
                Receipt.account_id == actor, Receipt.key.in_(keys))) == 1
            paid = db.execute(select(Ledger.resource, func.sum(Ledger.delta), func.count()).where(
                Ledger.world_id == wid, Ledger.correlation_id == mid,
                Ledger.reason == 'mission_supply_reservation').group_by(Ledger.resource)).all()
            assert {resource: (delta, count) for resource, delta, count in paid} == {
                resource: (-amount, 1) for resource, amount in quotes[winner]['cost'].items() if amount}
        assert enemy.get(f'/api/v1/worlds/{wid}/interceptions?direction=incoming').json() == []
        complete(wid, mid)
        # Replaying the winning envelope after physical completion remains a
        # receipt read, even though its army, world and contact frame changed.
        assert command(owner, f'/{wid}/missions/interception', payloads[winner], keys[winner]).json() == accepted.json()
        history = owner.get(f'/api/v1/worlds/{wid}/interceptions').json()
        assert len(history) == 1 and history[0]['resolution'] == 'missed' and history[0]['phase'] == 'completed'
