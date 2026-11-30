"""Real ordinary-player consent API, private views and authorized physical construction."""
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.cities.models import City
from app.database import sessions
from app.economy.kernel import settle_timeline
from app.exploration.models import CityPosition
from app.logistics import permissions, work
from app.logistics.models import RailPermit, RailTrack
from app.main import app
from app.security import origin
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import admin_command, command, player
from tests.test_market_api import tick
from tests.test_rail_work import catalog


def setup(owner, peer, stranger=None, *, grants=32, faction='foundry'):
    rules = catalog()
    rules = rules.model_copy(update={'rail': rules.rail.model_copy(update={'maximum_grants': grants})})
    with player(admin=True) as operator, patch('app.worlds.service.load_catalog', return_value=rules):
        made = admin_command(operator, '/worlds', {'name': 'Public rail consent', 'mode': 'public',
            'ruleset': 'market-1', 'reason': 'Isolated ordinary-player rail consent integration'})
    assert made.status_code == 201, made.text
    wid = UUID(made.json()['world_id'])
    with sessions.begin() as db:
        clock = db.get(WorldClock, wid)
        clock.game_us, clock.paused = 0, True
    ids = []
    for client, name in [(owner, 'Network Owner'), (peer, 'Rail Guest'), (stranger, 'Unrelated Observer')]:
        if client is None:
            continue
        joined = command(client, f'/{wid}/join', {'city_name': name, 'faction': faction})
        assert joined.status_code == 200, joined.text
        ids.append(UUID(joined.json()['result']['city_id']))
        built = command(client, f'/{wid}/city/construction', {'plot': 2, 'building': 'railway_station'})
        assert built.status_code == 200, built.text
    tick(wid, 1200)
    return wid, ids


def consent(client, wid, beneficiary, scope='network', allowed=True, key=None):
    return command(client, f'/{wid}/rail/permissions', {'beneficiary_city_id': str(beneficiary),
        'scope': scope, 'allowed': allowed}, key)


def listing(client, wid, direction='outgoing', suffix=''):
    response = client.get(f'/api/v1/worlds/{wid}/rail/permissions?direction={direction}{suffix}')
    assert response.status_code == 200, response.text
    return response.json()


def test_explicit_scoped_ordinary_player_consent_is_private_idempotent_revocable_and_quota_bounded():
    with player() as owner, player() as peer, player() as stranger:
        wid, (oid, pid, sid) = setup(owner, peer, stranger, grants=1)
        key = uuid4()
        granted = consent(owner, wid, pid, key=key)
        assert granted.status_code == 200, granted.text
        assert consent(owner, wid, pid, key=key).json() == granted.json()
        assert consent(owner, wid, pid).json()['result']['permission_id'] == granted.json()['result']['permission_id']
        visible = listing(peer, wid, 'incoming')
        assert len(visible) == 1 and visible[0]['owner_city_id'] == str(oid)
        assert set(visible[0]) == {'id', 'owner_city_id', 'beneficiary_city_id', 'scope', 'allowed', 'issued_us', 'revision'}
        assert not listing(stranger, wid) and not listing(stranger, wid, 'incoming')
        with sessions() as db:
            world = db.get(World, wid)
            assert permissions.allowed(db, world, oid, pid, 'network')
            assert not permissions.allowed(db, world, oid, pid, 'endpoint')
            assert not permissions.allowed(db, world, pid, oid, 'network')
            assert db.scalar(select(func.count()).select_from(RailPermit).where(RailPermit.world_id == wid)) == 1
        assert consent(owner, wid, pid, scope='endpoint').status_code == 200
        assert consent(owner, wid, sid).status_code == 409
        assert consent(owner, wid, pid, allowed=False).status_code == 200
        assert consent(owner, wid, sid).status_code == 409  # Endpoint consent still occupies the beneficiary slot.
        assert consent(owner, wid, pid, scope='endpoint', allowed=False).status_code == 200
        assert consent(owner, wid, sid).status_code == 200
        assert all(not row['allowed'] for row in listing(peer, wid, 'incoming'))
        assert len(listing(owner, wid, suffix='&limit=1')) == 1
        assert len(listing(owner, wid, suffix='&offset=1&limit=1')) == 1


def test_endpoint_permission_controls_real_build_and_revoke_only_affects_new_reservations():
    with player() as owner, player() as peer:
        wid, (oid, pid) = setup(owner, peer)
        with sessions.begin() as db:
            home = db.get(CityPosition, (wid, oid))
            dx = 1 if home.x < 128 else -1
            points = ((home.x, home.y), (home.x + dx, home.y))
            target = db.get(CityPosition, (wid, pid))
            target.x, target.y = points[-1]  # Explicit adjacent-city boundary fixture, not public repositioning.
        def reserve(points):
            with sessions.begin() as db:
                world = db.scalar(select(World).where(World.id == wid).with_for_update())
                city = db.get(City, oid)
                settle_timeline(db, world, city, world_catalog(db, world), db.get(WorldClock, wid).game_us)
                return work.start_build(db, world, city, world_catalog(db, world), 2,
                    uuid4(), points, db.get(WorldClock, wid).game_us).id
        with pytest.raises(HTTPException) as denied:
            reserve(points)
        assert denied.value.detail == 'rail_path_unavailable'
        assert consent(peer, wid, oid, scope='network').status_code == 200
        with pytest.raises(HTTPException):
            reserve(points)  # Network use alone does not permit construction on settlement land.
        assert consent(peer, wid, oid, scope='endpoint').status_code == 200
        jid = reserve(points)
        assert consent(peer, wid, oid, scope='endpoint', allowed=False).status_code == 200
        tick(wid, 1800)
        with sessions() as db:
            track = db.scalar(select(RailTrack).where(RailTrack.job_id.is_(None), RailTrack.world_id == wid))
            assert track is not None and track.commissioned_us is not None
            assert len(permissions.network(db, db.get(World, wid), db.get(City, pid), world_catalog(db, db.get(World, wid)))) == 0
        assert consent(owner, wid, pid).status_code == 200
        with sessions() as db:
            world = db.get(World, wid)
            assert len(permissions.network(db, world, db.get(City, pid), world_catalog(db, world))) == 1
        assert consent(owner, wid, pid, allowed=False).status_code == 200
        with sessions() as db:
            world = db.get(World, wid)
            assert not permissions.network(db, world, db.get(City, pid), world_catalog(db, world))
        assert jid is not None


def test_permission_auth_validation_rollback_and_append_only_history():
    with player() as owner, player() as peer, player() as outsider:
        wid, (oid, pid) = setup(owner, peer)
        path = f'/api/v1/worlds/{wid}/rail/permissions'
        body = {'beneficiary_city_id': str(pid), 'scope': 'network', 'allowed': True}
        with TestClient(app, base_url=origin, headers={'origin': origin}) as anonymous:
            assert anonymous.get(path).status_code == 401
            assert anonymous.post(path, json=body, headers={'Idempotency-Key': str(uuid4())}).status_code == 401
        assert outsider.get(path).status_code == 404
        assert command(outsider, f'/{wid}/rail/permissions', body).status_code == 404
        for extra in [{'allowed': 1}, {'scope': 'all'}, {'owner_city_id': str(oid)}]:
            assert command(owner, f'/{wid}/rail/permissions', {**body, **extra}).status_code == 422
        assert consent(owner, wid, oid).status_code == 409
        assert consent(owner, wid, uuid4()).status_code == 404
        assert owner.get(path + '?limit=51').status_code == 422
        assert owner.get(path + '?offset=-1').status_code == 422
        rejected = owner.post(path, json=body, headers={'X-CSRF-Token': 'invalid', 'Idempotency-Key': str(uuid4())})
        assert rejected.status_code == 403
        assert owner.post(path, json=body, headers={'origin': 'https://foreign.invalid',
            'Idempotency-Key': str(uuid4())}).status_code == 403
        with patch('app.logistics.permissions.notify', side_effect=RuntimeError('Forced consent notification failure')):
            with pytest.raises(RuntimeError, match='notification failure'):
                consent(owner, wid, pid)
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(RailPermit).where(RailPermit.world_id == wid)) == 0
        granted = consent(owner, wid, pid)
        assert granted.status_code == 200
        permit_id = UUID(granted.json()['result']['permission_id'])
        for action in ['update', 'delete']:
            with pytest.raises(DBAPIError), sessions.begin() as db:
                row = db.get(RailPermit, permit_id)
                if action == 'update':
                    row.allowed = False
                else:
                    db.delete(row)
                db.flush()
        assert listing(peer, wid, 'incoming')[0]['allowed'] is True


def test_permissions_cannot_cross_worlds_or_activate_legacy_market_catalogs():
    with player() as owner, player() as peer:
        wid, (oid, pid) = setup(owner, peer)
        foreign, (_, foreign_pid) = setup(owner, peer)
        assert consent(owner, wid, foreign_pid).status_code == 404
        assert consent(owner, wid, pid).status_code == 200
        assert not listing(peer, foreign, 'incoming')
        with pytest.raises(IntegrityError), sessions.begin() as db:
            world = db.get(World, wid)
            db.add(RailPermit(id=uuid4(), world_id=wid, catalog_id=world.catalog_id,
                owner_city_id=oid, owner_account_id=db.get(City, oid).account_id,
                beneficiary_city_id=foreign_pid, beneficiary_account_id=db.get(City, foreign_pid).account_id,
                scope='network', allowed=True, issued_us=0, revision=9999999))
            db.flush()
        with player(admin=True) as operator:
            made = admin_command(operator, '/worlds', {'name': 'Legacy market consent denied', 'mode': 'public',
                'ruleset': 'market-1', 'reason': 'Preserve old immutable market snapshot without rail activation'})
        legacy = made.json()['world_id']
        assert command(owner, f'/{legacy}/join', {'city_name': 'Legacy Owner', 'faction': 'foundry'}).status_code == 200
        response = consent(owner, legacy, uuid4())
        assert response.status_code == 409 and response.json()['detail'] == 'rail_not_active'
        assert owner.get(f'/api/v1/worlds/{legacy}/rail/permissions').status_code == 409
