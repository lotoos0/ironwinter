"""Durable private mission consent; source-only rules and explicit army fixtures."""
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.cities.models import City
from app.content import catalog_id, load_catalog
from app.database import sessions
from app.diplomacy import supply_permissions as permissions
from app.diplomacy.supply_models import SupplyPermit
from app.exploration.missions import Mission
from app.models import Account
from app.worlds.models import World, WorldClock
from app.worlds.service import execute_command, visible_world
from tests.test_city import command, player
from tests.test_field_supply_service import setup


def boundary(operator, owner, peer, *, cap=32):
    if cap == 32:
        wid, cid, oid, mid, _ = setup(operator, owner, peer, ruleset='friendly-supply-1')
    else:
        rules = load_catalog('friendly-supply-1')
        data = rules.model_dump(exclude_unset=True)
        data['field_supply']['friendly']['maximum_active_grants'] = cap
        # Explicit isolated quota boundary, never altered normal acquisition.
        with patch('app.worlds.service.load_catalog', return_value=type(rules).model_validate(data)):
            wid, cid, oid, mid, _ = setup(operator, owner, peer, ruleset='friendly-supply-1')
    with sessions() as db:
        guest = db.scalar(select(City).where(City.world_id == wid, City.id != cid))
        return wid, cid, oid, mid, guest.id, guest.account_id


def change(wid, actor, mid, guest, allowed=True, key=None, revision=None):
    key = key or uuid4()
    body = permissions.SetSupplyPermission(recipient_id=mid, beneficiary_city_id=guest,
        allowed=allowed, expected_revision=revision)
    with sessions() as db:
        return execute_command(db, actor, key, ['supply-permission', str(wid), body.model_dump(mode='json')],
            lambda: permissions.set_permission(db, visible_world(db, wid, actor, lock=True), actor, key, body))


def test_real_consent_is_private_idempotent_revocable_and_survives_new_sessions():
    with player(admin=True) as operator, player() as owner, player() as peer, player() as stranger:
        wid, cid, oid, mid, guest, guest_actor = boundary(operator, owner, peer)
        key = uuid4()
        first = change(wid, oid, mid, guest, key=key)
        assert change(wid, oid, mid, guest, key=key) == first
        assert change(wid, oid, mid, guest).result == first.result  # no-op desired state
        with sessions() as db:
            world = db.get(World, wid)
            assert db.scalar(select(func.count()).select_from(SupplyPermit).where(SupplyPermit.world_id == wid)) == 1
            assert permissions.allowed(db, world, db.get(Mission, mid), db.get(City, guest))
            own = permissions.overview(db, world, oid, 'outgoing')
            incoming = permissions.overview(db, world, guest_actor, 'incoming')
            assert own == incoming and len(own) == 1
            assert set(own[0].model_dump()) == {'id', 'recipient_id', 'owner_city_id', 'beneficiary_city_id',
                'owner_city_name', 'beneficiary_city_name', 'allowed', 'issued_us', 'revision'}
            assert own[0].owner_city_name == 'Field Supplier' and own[0].beneficiary_city_name == 'Unrelated Player'
            assert permissions.overview(db, world, guest_actor, 'outgoing') == []
            assert not db.new and not db.dirty
        revoked = change(wid, oid, mid, guest, False)
        assert revoked.result['allowed'] is False
        with sessions() as db:
            world = db.get(World, wid)
            assert not permissions.allowed(db, world, db.get(Mission, mid), db.get(City, guest))
            rows = db.scalars(select(SupplyPermit).where(SupplyPermit.world_id == wid).order_by(SupplyPermit.revision)).all()
            assert [r.allowed for r in rows] == [True, False]
        change(wid, oid, mid, guest)
        with sessions() as db:
            assert permissions.allowed(db, db.get(World, wid), db.get(Mission, mid), db.get(City, guest))
        email = stranger.get('/api/v1/auth/session').json()['email']
        with sessions() as db:
            stranger_id = db.scalar(select(Account.id).where(Account.email == email))
        with sessions() as db, pytest.raises(HTTPException) as error:
            permissions.overview(db, db.get(World, wid), stranger_id, 'incoming')
        assert error.value.status_code == 404


def test_foreign_mission_self_invalid_revision_and_cross_world_cannot_create_consent():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, oid, mid, guest, guest_actor = boundary(operator, owner, peer)
        for actor, target, beneficiary, revision, status in [
                (guest_actor, mid, cid, None, 404), (oid, uuid4(), guest, None, 404),
                (oid, mid, cid, None, 409), (oid, mid, uuid4(), None, 404),
                (oid, mid, guest, 999999, 409)]:
            with pytest.raises(HTTPException) as error:
                change(wid, actor, target, beneficiary, revision=revision)
            assert error.value.status_code == status
        other, _, _, _, foreign, _ = boundary(operator, owner, peer)
        assert other != wid
        with pytest.raises(HTTPException) as error:
            change(wid, oid, mid, foreign)
        assert error.value.status_code == 404
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(SupplyPermit).where(SupplyPermit.world_id == wid)) == 0


def test_actual_scoped_foreign_keys_and_history_trigger_reject_tampering():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, oid, mid, guest, guest_actor = boundary(operator, owner, peer)
        change(wid, oid, mid, guest)
        for delete in [False, True]:
            with pytest.raises(DBAPIError) as error, sessions.begin() as db:
                row = db.scalar(select(SupplyPermit).where(SupplyPermit.world_id == wid))
                if delete:
                    db.delete(row)
                else:
                    row.allowed = False
                db.flush()
            assert 'Supply permission history is immutable' in str(error.value)
        with pytest.raises(IntegrityError) as error, sessions.begin() as db:
            world = db.get(World, wid)
            db.add(SupplyPermit(id=uuid4(), world_id=wid, catalog_id=world.catalog_id,
                recipient_id=mid, recipient_kind='scout', owner_city_id=cid, owner_account_id=uuid4(),
                beneficiary_city_id=guest, beneficiary_account_id=guest_actor,
                allowed=True, issued_us=0, revision=999999))
            db.flush()
        assert error.value.orig.sqlstate == '23503'


def test_competing_grants_obey_world_locked_quota_and_revocation_releases_capacity():
    with player(admin=True) as operator, player() as owner, player() as peer, player() as third:
        wid, cid, oid, mid, guest, _ = boundary(operator, owner, peer, cap=1)
        joined = command(third, f'/{wid}/join', {'city_name': 'Second Supplier', 'faction': 'black_oil'})
        assert joined.status_code == 200, joined.text
        with sessions() as db:
            other = db.scalar(select(City.id).where(City.world_id == wid, City.name == 'Second Supplier'))

        def attempt(city):
            try:
                return city, change(wid, oid, mid, city).result['allowed']
            except HTTPException as error:
                return city, error.detail

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, [guest, other]))
        assert sorted(str(result) for _, result in results) == ['True', 'supply_permission_capacity']
        winner = next(city for city, result in results if result is True)
        loser = other if winner == guest else guest
        change(wid, oid, mid, winner, False)
        assert change(wid, oid, mid, loser).result['allowed'] is True
        with sessions() as db:
            world = db.get(World, wid)
            assert len([p for p in permissions.current(db, world, owner=cid) if p.allowed]) == 1


def test_recall_invalidates_right_without_rewriting_history_and_revoke_still_works():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, oid, mid, guest, guest_actor = boundary(operator, owner, peer, cap=1)
        change(wid, oid, mid, guest)
        with sessions.begin() as db:
            db.get(Mission, mid).recall_requested_us = db.get(WorldClock, wid).game_us
        with sessions() as db:
            assert not permissions.allowed(db, db.get(World, wid), db.get(Mission, mid), db.get(City, guest))
        with pytest.raises(HTTPException) as error:
            change(wid, oid, mid, guest)
        assert error.value.detail == 'field_supply_recipient_unavailable'
        assert change(wid, oid, mid, guest, False).result['allowed'] is False


def test_old_world_cannot_issue_foreign_supply_rights_and_hashes_stay_unchanged():
    assert catalog_id(load_catalog('field-supply-1')) == 'f1976cde60dcb8bcffcaaebe7e8fe4438c8b7c07a6a534550df16c20929da76e'
    assert catalog_id(load_catalog('civic-progression-1')) == '9918fb2752e4b0f5bbb761c330a4555cb20a6bfa7db2d3931da3c2494da4f9dc'
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, oid, mid, _ = setup(operator, owner, peer)
        with sessions() as db:
            guest = db.scalar(select(City).where(City.world_id == wid, City.id != cid)).id
        with pytest.raises(HTTPException) as error:
            change(wid, oid, mid, guest)
        assert error.value.detail == 'friendly_supply_not_active'
