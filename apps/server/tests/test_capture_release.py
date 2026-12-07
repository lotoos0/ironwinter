"""Real custody, two-party settlement and rollback; explicit battle fixtures."""
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from fastapi.testclient import TestClient

from app.cities.models import City, Ledger
from app.commanders.custody_models import CommanderCapture, CaptureResolution
from app.commanders.models import Commander
from app.content import load_catalog
from app.database import sessions
from app.main import app
from app.security import origin
from app.economy.engine import Trace, change_stock
from app.economy.kernel import replan_city
from app.economy.persistence import load_state, save_state
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_city import admin_command, command, player
from tests.test_commander_custody import scenario, exact_boundary


def ready(operator, captor, owner, *, speed=1):
    wid, a, d, cid, mid, due = scenario(operator, captor, owner, speed=speed)
    exact_boundary(wid, due)
    response = owner.get(f'/api/v1/worlds/{wid}/commanders/captures')
    assert response.status_code == 200, response.text
    rows = response.json()
    assert len(rows) == 1 and rows[0]['status'] == 'held'
    return wid, a, d, cid, rows[0]


def resolve(client, wid, capture, action='ransom', key=None, **extra):
    return command(client, f'/{wid}/commanders/captures/resolve', {
        'capture_id': capture['capture_id'], 'action': action, 'confirm': True, **extra}, key)


def totals(wid, ids):
    with sessions() as db:
        world = db.get(World, wid)
        catalog = world_catalog(db, world)
        return {cid: load_state(db, world, db.get(City, cid), catalog).total('credits') for cid in ids}


def assert_payment(wid, amount):
    with sessions() as db:
        entries = db.execute(select(Ledger.reason, func.sum(Ledger.delta)).where(Ledger.world_id == wid,
            Ledger.reason.in_(['commander_ransom_paid', 'commander_ransom_received'])).group_by(Ledger.reason)).all()
        assert dict(entries) == ({'commander_ransom_paid': -amount, 'commander_ransom_received': amount} if amount else {})
        assert db.scalar(select(func.count()).select_from(CaptureResolution).where(CaptureResolution.world_id == wid)) == 1


@pytest.mark.parametrize('speed', [1, 5, 10])
def test_actual_ransom_conserves_both_credits_and_retries_original_receipt_without_recapture(speed):
    with player(admin=True) as operator, player() as captor, player() as owner:
        wid, a, d, cid, capture = ready(operator, captor, owner, speed=speed)
        before = totals(wid, [a, d])
        key = uuid4()
        paid = resolve(owner, wid, capture, key=key)
        assert paid.status_code == 200, paid.text
        amount = capture['ransom_quantity']
        assert paid.json()['result']['paid_quantity'] == amount
        assert resolve(owner, wid, capture, key=key).json() == paid.json()
        assert resolve(owner, wid, capture, 'release', key).status_code == 409
        assert resolve(owner, wid, capture).status_code == 409
        assert resolve(captor, wid, capture, 'release').status_code == 409
        after = totals(wid, [a, d])
        assert sum(before.values()) == sum(after.values())
        assert after[a] > before[a] and after[d] < before[d]
        assert_payment(wid, amount)
        with sessions() as db:
            row = db.get(Commander, cid)
            assert row.condition == 'ready' and row.role is None and row.unavailable_until_us == 0
            assert row.equipment
        history = owner.get(f'/api/v1/worlds/{wid}/commanders/captures').json()[0]
        held = captor.get(f'/api/v1/worlds/{wid}/commanders/captures?direction=held').json()[0]
        assert history['status'] == held['status'] == 'ransom'
        assert history['remaining_real_us'] == 0 and held['commander_id'] is None
        exact_boundary(wid, capture['release_due_us']+1)
        subprocess.run([sys.executable, '-c', 'from uuid import UUID; from app.worker import process_world; '
            f"process_world(UUID('{wid}'))"], check=True, timeout=30)
        assert resolve(owner, wid, capture, key=key).json() == paid.json()
        assert_payment(wid, amount)


def test_captor_can_release_without_payment_and_neither_party_can_assume_the_others_action():
    with player(admin=True) as operator, player() as captor, player() as owner:
        wid, a, d, cid, capture = ready(operator, captor, owner)
        before = totals(wid, [a, d])
        assert resolve(owner, wid, capture, 'release').status_code == 403
        assert resolve(captor, wid, capture).status_code == 403
        key = uuid4()
        released = resolve(captor, wid, capture, 'release', key)
        assert released.status_code == 200, released.text
        assert released.json()['result']['reason'] == 'released'
        assert released.json()['result']['commander_id'] is None
        assert resolve(captor, wid, capture, 'release', key).json() == released.json()
        assert totals(wid, [a, d]) == before
        assert_payment(wid, 0)
        with sessions.begin() as db:
            assert db.get(Commander, cid).condition == 'ready'
            with pytest.raises(DBAPIError), db.begin_nested():
                db.execute(text('UPDATE commander_capture_resolutions SET reason=reason WHERE world_id=:world'), {'world': wid})


@pytest.mark.parametrize('offset', [0, 1])
def test_expiry_never_charges_a_stale_ransom_or_creates_an_early_resolution(offset):
    with player(admin=True) as operator, player() as captor, player() as owner:
        wid, a, d, cid, capture = ready(operator, captor, owner)
        exact_boundary(wid, capture['release_due_us']+offset)
        before = totals(wid, [a, d])
        assert resolve(owner, wid, capture).status_code == 409
        assert resolve(captor, wid, capture, 'release').status_code == 409
        assert totals(wid, [a, d]) == before
        view = owner.get(f'/api/v1/worlds/{wid}/commanders/captures').json()[0]
        assert view['status'] == 'expired' and view['remaining_real_us'] == 0
        assert view['resolved_us'] == capture['release_due_us']
        with sessions() as db:
            assert db.get(CaptureResolution, (wid, UUID(capture['capture_id']))) is None


def test_payment_failure_after_real_resolution_rolls_back_both_cities_and_commander_then_exact_retry():
    with player(admin=True) as operator, player() as captor, player() as owner:
        wid, a, d, cid, capture = ready(operator, captor, owner)
        before = totals(wid, [a, d])
        key = uuid4()
        with patch('app.commanders.release.notify', side_effect=RuntimeError('Injected after real resolution')), pytest.raises(RuntimeError, match='Injected'):
            resolve(owner, wid, capture, key=key)
        assert totals(wid, [a, d]) == before
        with sessions() as db:
            assert db.get(CaptureResolution, (wid, UUID(capture['capture_id']))) is None
            assert db.get(Commander, cid).condition == 'captured'
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason.in_(['commander_ransom_paid', 'commander_ransom_received']))) == 0
        retried = resolve(owner, wid, capture, key=key)
        assert retried.status_code == 200, retried.text
        assert_payment(wid, capture['ransom_quantity'])


def test_two_actual_accounts_race_free_release_and_ransom_without_double_resolution_or_deadlock():
    with player(admin=True) as operator, player() as captor, player() as owner:
        wid, a, d, cid, capture = ready(operator, captor, owner)
        before = totals(wid, [a, d])
        with ThreadPoolExecutor(max_workers=2) as pool:
            pay = pool.submit(resolve, owner, wid, capture)
            free = pool.submit(resolve, captor, wid, capture, 'release')
            paid, released = pay.result(timeout=30), free.result(timeout=30)
        assert sorted([paid.status_code, released.status_code]) == [200, 409], (paid.text, released.text)
        amount = capture['ransom_quantity'] if paid.status_code == 200 else 0
        assert_payment(wid, amount)
        assert sum(totals(wid, [a, d]).values()) == sum(before.values())


@pytest.mark.parametrize('full_captor', [False, True])
def test_unaffordable_or_full_destination_fails_without_losing_credits_or_releasing(full_captor):
    with player(admin=True) as operator, player() as captor, player() as owner:
        wid, a, d, cid, capture = ready(operator, captor, owner)
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            catalog = world_catalog(db, world)
            city = db.get(City, a if full_captor else d)
            state = load_state(db, world, city, catalog)
            delta = state.plan.capacities['credits']-state.total('credits') if full_captor else -state.stocks['credits']
            trace = Trace()
            change_stock(state, 'credits', delta, 'ransom_boundary_fixture', trace)
            save_state(db, world, city, catalog, state, trace)
            replan_city(db, world, city, catalog)
        before = totals(wid, [a, d])
        denied = resolve(owner, wid, capture)
        assert denied.status_code == 409 and denied.json()['detail'] == ('ransom_capacity' if full_captor else 'insufficient_resources'), denied.text
        assert totals(wid, [a, d]) == before
        with sessions() as db:
            assert db.get(Commander, cid).condition == 'captured'
            assert db.get(CaptureResolution, (wid, UUID(capture['capture_id']))) is None


def test_history_privacy_http_guards_and_native_frozen_price_deadline_and_actor_scope():
    with player(admin=True) as operator, player() as captor, player() as owner, player() as third:
        wid, a, d, cid, capture = ready(operator, captor, owner)
        assert command(third, f'/{wid}/join', {'city_name': 'Unrelated custody member', 'faction': 'foundry'}).status_code == 200
        assert third.get(f'/api/v1/worlds/{wid}/commanders/captures').json() == []
        assert third.get(f'/api/v1/worlds/{wid}/commanders/captures?direction=held').json() == []
        assert resolve(third, wid, capture).status_code == 404
        expected = {'capture_id', 'commander_id', 'call_sign', 'other_city_id', 'other_city_name', 'captured_us',
            'release_due_us', 'remaining_real_us', 'ransom_quantity', 'status', 'resolved_us', 'paid_quantity'}
        assert set(capture) == expected and capture['commander_id'] == str(cid)
        held = captor.get(f'/api/v1/worlds/{wid}/commanders/captures?direction=held').json()[0]
        assert set(held) == expected and held['commander_id'] is None
        with patch('app.worlds.service.load_catalog', return_value=load_catalog('commander-capture-1')):
            created = admin_command(operator, '/worlds', {'name': 'Other custody world', 'ruleset': 'city-combat-1',
                'reason': 'Verify same-account custody world isolation'})
        assert created.status_code == 201, created.text
        other = UUID(created.json()['world_id'])
        assert command(owner, f'/{other}/join', {'city_name': 'Other custody owner', 'faction': 'foundry'}).status_code == 200
        assert owner.get(f'/api/v1/worlds/{other}/commanders/captures').json() == []
        assert resolve(owner, other, capture).status_code == 404
        assert owner.get(f'/api/v1/worlds/{wid}/commanders/captures?offset=1').json() == []
        assert owner.get(f'/api/v1/worlds/{wid}/commanders/captures?limit=51').status_code == 422
        url = f'/api/v1/worlds/{wid}/commanders/captures/resolve'
        body = {'capture_id': capture['capture_id'], 'action': 'ransom', 'confirm': True}
        with TestClient(app, base_url=origin, headers={'origin': origin}) as anonymous:
            assert anonymous.get(f'/api/v1/worlds/{wid}/commanders/captures').status_code == 401
            assert anonymous.post(url, json=body, headers={'Idempotency-Key': str(uuid4())}).status_code == 401
        assert owner.post(url, json=body, headers={'X-CSRF-Token': '', 'Idempotency-Key': str(uuid4())}).status_code == 403
        csrf = owner.get('/api/v1/auth/session').json()['csrf']
        assert owner.post(url, json=body, headers={'Origin': 'https://invalid.example', 'X-CSRF-Token': csrf,
            'Idempotency-Key': str(uuid4())}).status_code == 403
        stale = resolve(owner, wid, capture, expected_revision=0)
        assert stale.status_code == 409 and stale.json()['detail'] == 'revision_conflict', stale.text
        for field, value in [('confirm', 1), ('confirm', False), ('ransom_quantity', 1), ('expected_revision', True)]:
            assert command(owner, f'/{wid}/commanders/captures/resolve', {**body, field: value}).status_code == 422
        with sessions.begin() as db:
            row = db.get(CommanderCapture, (wid, UUID(capture['capture_id'])))
            values = {name: getattr(row, name) for name in ['world_id', 'city_id', 'account_id', 'captor_city_id',
                'captor_account_id', 'captured_us', 'release_due_us', 'ransom_quantity']}
            values.update(capture_id=row.id, actor_city_id=row.city_id, actor_account_id=row.account_id,
                command_id=uuid4(), resolved_us=row.captured_us, world_revision=0, reason='ransom', paid_quantity=row.ransom_quantity)
            for changes in [{'paid_quantity': row.ransom_quantity-1}, {'resolved_us': row.release_due_us},
                    {'ransom_quantity': row.ransom_quantity+1, 'paid_quantity': row.ransom_quantity+1},
                    {'actor_city_id': row.captor_city_id, 'actor_account_id': row.captor_account_id}]:
                with pytest.raises(IntegrityError), db.begin_nested():
                    db.execute(CaptureResolution.__table__.insert().values(**{**values, **changes}))
