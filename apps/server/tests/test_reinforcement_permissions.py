"""Real recipient consent transactions; source/discovery boundaries are fixtures."""
from unittest.mock import patch
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.cities.models import City
from app.content import Catalog, catalog_id, load_catalog
from app.database import sessions
from app.diplomacy import reinforcement_permissions as service
from app.diplomacy.protection import party
from app.diplomacy.reinforcement_models import ReinforcementPermit
from app.main import app
from app.security import origin
from app.worlds.models import World, WorldClock
from app.worlds.service import execute_command, visible_world, world_catalog
from tests.test_city import player
from tests.test_relations_api import act, discover, setup


def boundary(operator, host, provider, third=None, *, cap=32, enabled=True, discover_third=True):
    data = load_catalog('interception-1').model_dump(exclude_unset=True)
    if enabled:
        data['version'] = f'reinforcement-consent-{cap}-fixture'
        data['reinforcement'] = {'algorithm': 'reinforcement-1', 'maximum_active_grants': cap}
    with patch('app.worlds.service.load_catalog', return_value=Catalog.model_validate(data)):
        wid, ids = setup(operator, host, provider, third, ruleset='interception-1')
    for client, identifier in [(host, ids[1]), (provider, ids[0])]:
        discover(wid, client, identifier)
    if third and discover_third:
        discover(wid, host, ids[2])
    return wid, ids


def change(wid, client, provider, allowed=True, *, key=None, revision=None):
    actor = client.get('/api/v1/auth/session').json()['email']
    with sessions() as db:
        from app.models import Account
        account = db.scalar(select(Account.id).where(Account.email == actor))
    body = service.SetReinforcementPermission(provider_city_id=provider, allowed=allowed, expected_revision=revision)
    key = key or uuid4()
    with sessions() as db:
        return execute_command(db, account, key, ['reinforcement-consent', str(wid), body.model_dump(mode='json')],
            lambda: service.set_permission(db, visible_world(db, wid, account, lock=True), account, key, body))


def permitted(wid, recipient, provider):
    with sessions() as db:
        return service.permitted(db, db.get(World, wid), db.get(City, recipient), db.get(City, provider))


def test_actual_host_grant_retry_reverse_scope_revoke_and_protection_preservation():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, (cid, pid) = boundary(operator, host, provider)
        with sessions() as db:
            world = db.get(World, wid)
            protections = [party(db, world, db.get(City, identifier), world_catalog(db, world)).protection
                for identifier in (cid, pid)]
        assert permitted(wid, cid, pid) is None
        key = uuid4()
        first = change(wid, host, pid, key=key)
        assert change(wid, host, pid, key=key) == first
        assert change(wid, host, pid).result == first.result
        assert permitted(wid, cid, pid) is not None
        assert permitted(wid, pid, cid) is None
        with sessions() as db:
            world = db.get(World, wid)
            assert [party(db, world, db.get(City, identifier), world_catalog(db, world)).protection
                for identifier in (cid, pid)] == protections
            assert db.scalar(select(func.count()).select_from(ReinforcementPermit).where(
                ReinforcementPermit.world_id == wid)) == 1
        change(wid, host, pid, False)
        assert permitted(wid, cid, pid) is None
        # Original accepted command remains a receipt read, not a new grant.
        assert change(wid, host, pid, key=key) == first
        assert permitted(wid, cid, pid) is None
        change(wid, host, pid)
        assert permitted(wid, cid, pid) is not None


def test_actual_war_blocks_effective_rights_and_grants_but_never_host_revocation():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, (cid, pid) = boundary(operator, host, provider)
        change(wid, host, pid)
        assert act(provider, wid, cid, 'declare_war', 0).status_code == 200
        assert permitted(wid, cid, pid) is None
        with pytest.raises(HTTPException) as denied:
            change(wid, host, pid)
        assert denied.value.detail == 'reinforcement_hostile_relation'
        change(wid, host, pid, False)
        assert permitted(wid, cid, pid) is None


def test_active_grant_quota_counts_latest_pair_state_and_revoke_frees_slot():
    with player(admin=True) as operator, player() as host, player() as provider, player() as third:
        wid, (cid, pid, tid) = boundary(operator, host, provider, third, cap=1)
        change(wid, host, pid)
        with pytest.raises(HTTPException) as denied:
            change(wid, host, tid)
        assert denied.value.detail == 'reinforcement_permission_capacity'
        change(wid, host, pid, False)
        change(wid, host, tid)
        assert permitted(wid, cid, pid) is None and permitted(wid, cid, tid) is not None


def test_two_actual_owner_sessions_cannot_race_past_the_active_grant_quota():
    with player(admin=True) as operator, player() as host, player() as provider, player() as third:
        wid, (cid, pid, tid) = boundary(operator, host, provider, third, cap=1)
        ready = Barrier(2)
        headers, cookies = dict(host.headers), dict(host.cookies)

        def send(target):
            with TestClient(app, base_url=origin, headers=headers, cookies=cookies) as tab:
                ready.wait(timeout=10)
                try:
                    change(wid, tab, target)
                    return 'accepted'
                except HTTPException as error:
                    assert error.status_code == 409
                    return error.detail

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(send, (pid, tid)))
        assert sorted(results) == ['accepted', 'reinforcement_permission_capacity']
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(ReinforcementPermit).where(
                ReinforcementPermit.world_id == wid)) == 1
        assert sum(permitted(wid, cid, target) is not None for target in (pid, tid)) == 1


def test_native_consent_history_is_immutable_and_binds_provider_account():
    with player(admin=True) as operator, player() as host, player() as provider, player() as third:
        wid, (cid, pid, tid) = boundary(operator, host, provider, third)
        change(wid, host, pid)
        for operation in ['UPDATE reinforcement_permits SET allowed=false', 'DELETE FROM reinforcement_permits']:
            with sessions() as db:
                with pytest.raises(DBAPIError):
                    db.execute(text(operation+' WHERE world_id=:world'), {'world': wid})
                    db.flush()
                db.rollback()
        with sessions() as db:
            old = service.current(db, db.get(World, wid), cid, pid)
            fields = {column.name: getattr(old, column.name) for column in ReinforcementPermit.__table__.columns}
            fields.update(id=uuid4(), revision=999999, provider_account_id=db.get(City, tid).account_id)
            db.add(ReinforcementPermit(**fields))
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()
        assert permitted(wid, cid, pid) is not None


def test_undiscovered_real_city_and_foreign_world_are_not_permission_targets():
    with player(admin=True) as operator, player() as host, player() as provider, player() as third:
        wid, (cid, pid, tid) = boundary(operator, host, provider, third, discover_third=False)
        foreign, (_, foreign_provider) = boundary(operator, host, provider)
        assert foreign != wid
        for target in (tid, foreign_provider):
            with pytest.raises(HTTPException) as denied:
                change(wid, host, target)
            assert denied.value.status_code == 404 and denied.value.detail == 'reinforcement_city_not_found'
            assert permitted(wid, cid, target) is None
        assert permitted(wid, cid, pid) is None


def test_legacy_scope_self_unknown_and_stale_fail_without_grant():
    with player(admin=True) as operator, player() as host, player() as provider:
        legacy, (cid, pid) = boundary(operator, host, provider, enabled=False)
        with pytest.raises(HTTPException) as denied:
            change(legacy, host, pid)
        assert denied.value.detail == 'reinforcement_not_active'
        assert permitted(legacy, cid, pid) is None
        wid, (cid, pid) = boundary(operator, host, provider)
        with sessions() as db:
            revision = db.get(WorldClock, wid).revision
        for target, code in [(cid, 'reinforcement_permission_self'), (uuid4(), 'reinforcement_city_not_found')]:
            with pytest.raises(HTTPException) as denied:
                change(wid, host, target)
            assert denied.value.detail == code
        change(wid, host, pid)
        with pytest.raises(HTTPException) as denied:
            change(wid, host, pid, False, revision=revision)
        assert denied.value.detail == 'revision_conflict'
        assert permitted(wid, cid, pid) is not None
        for invalid in [1, 'true', None]:
            with pytest.raises(ValidationError):
                service.SetReinforcementPermission(provider_city_id=pid, allowed=invalid)
    assert catalog_id(load_catalog('interception-1')) == '90197a69882c2a7deb0bc5e488d7364e6d33cd4490ae688346547c974ac757db'
