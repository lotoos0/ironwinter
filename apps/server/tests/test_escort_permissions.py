"""Real convoy consent transactions; explicit source/rail/force/spawn fixtures.

No escort army movement or combat is claimed. Carrier transport is real.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.cities.models import City
from app.content import Catalog, catalog_id, load_catalog
from app.database import sessions
from app.diplomacy import escort_permissions as service
from app.diplomacy.escort_models import EscortPermit
from app.exploration.missions import Mission
from app.worlds.models import World, WorldClock
from app.worlds.service import execute_command, visible_world
from tests.test_city import command, player
from tests.test_interception_paid_air import finish
from tests.test_market_shipments import send
from tests.test_rail_permissions import consent
from tests.test_rail_shipments import setup as railway
from tests.test_rail_work import catalog as rail_catalog
from tests.test_relations_api import discover, act


def scenario(owner, peer, *, enabled=True, orders=None, retry_seconds=None, grants=1):
    data = load_catalog('interception-1').model_dump(exclude_unset=True)
    rails = rail_catalog().model_dump(exclude_unset=True)
    data['version'] = 'escort-consent-fixture'
    data['rail'] = rails['rail']
    if retry_seconds is not None:
        data['rail']['blocked_retry_seconds'] = retry_seconds
    data['buildings']['railway_station'] = rails['buildings']['railway_station']
    if enabled:
        data['escort'] = {'algorithm': 'escort-1', 'maximum_active_grants': grants}
        if orders is not None:
            data['escort']['maximum_active_orders'] = orders
    with patch('tests.test_rail_permissions.catalog', return_value=Catalog.model_validate(data)):
        wid, cid, pid, army, trade, _ = railway(owner, peer)
    assert consent(peer, wid, cid).status_code == 200
    mid = send(wid, cid, army, trade)
    with sessions() as db:
        actor = db.get(City, cid).account_id
    return wid, cid, pid, actor, mid


def issue(wid, actor, mid, provider, allowed=True, *, key=None, revision=None):
    body = service.SetEscortPermission(convoy_mission_id=mid, provider_city_id=provider,
        allowed=allowed, expected_revision=revision)
    key = key or uuid4()
    with sessions() as db:
        return execute_command(db, actor, key, ['escort-consent', str(wid), body.model_dump(mode='json')],
            lambda: service.set_permission(db, visible_world(db, wid, actor, lock=True), actor, key, body))


def test_real_carrier_owner_grant_noop_revoke_regrant_and_exact_old_retry():
    with player() as owner, player() as peer:
        wid, cid, pid, actor, mid = scenario(owner, peer)
        try:
            key = uuid4()
            granted = issue(wid, actor, mid, pid, key=key)
            assert issue(wid, actor, mid, pid, key=key) == granted
            with sessions() as db:
                revision = db.get(WorldClock, wid).revision
                trip = db.get(Mission, mid)
                physical = (trip.step, trip.due_us, trip.status, trip.plan_hash, dict(trip.supplies))
                first = service.permitted(db, db.get(World, wid), trip, db.get(City, pid)).id
            assert issue(wid, actor, mid, pid).result == granted.result
            with sessions() as db:
                assert db.get(WorldClock, wid).revision == revision
            issue(wid, actor, mid, pid, False)
            assert issue(wid, actor, mid, pid, key=key) == granted
            with sessions() as db:
                assert service.permitted(db, db.get(World, wid), db.get(Mission, mid), db.get(City, pid)) is None
            again = issue(wid, actor, mid, pid)
            assert again.result['permission_id'] != str(first)
            with sessions() as db:
                trip = db.get(Mission, mid)
                assert (trip.step, trip.due_us, trip.status, trip.plan_hash, dict(trip.supplies)) == physical
                assert db.scalar(select(func.count()).select_from(EscortPermit).where(EscortPermit.world_id == wid)) == 3
                buyer = db.get(City, pid).account_id
                outgoing = service.permissions(db, db.get(World, wid), actor, 'outgoing')
                incoming = service.permissions(db, db.get(World, wid), buyer, 'incoming')
                assert len(outgoing) == len(incoming) == 1
                assert outgoing[0].id == incoming[0].id
                assert outgoing[0].other_city_id == pid and incoming[0].other_city_id == cid
                assert set(outgoing[0].model_dump()) == {'id', 'convoy_mission_id', 'other_city_id',
                    'other_city_name', 'allowed', 'issued_us', 'revision'}
                assert service.permissions(db, db.get(World, wid), buyer, 'outgoing') == []
                assert service.permissions(db, db.get(World, wid), actor, 'outgoing', offset=1) == []
                read_revision = db.get(WorldClock, wid).revision
                for options in [{'offset':-1}, {'offset':True}, {'limit':101}]:
                    with pytest.raises(HTTPException) as bad_page:
                        service.permissions(db, db.get(World, wid), actor, 'outgoing', **options)
                    assert bad_page.value.status_code == 422
                assert db.get(WorldClock, wid).revision == read_revision
            with pytest.raises(HTTPException) as denied:
                issue(wid, buyer, mid, pid)
            assert denied.value.status_code == 404
            for statement in ['UPDATE escort_permits SET allowed=false', 'DELETE FROM escort_permits']:
                with sessions() as db:
                    with pytest.raises(DBAPIError):
                        db.execute(text(statement+' WHERE world_id=:world'), {'world':wid})
                    db.rollback()
        finally:
            finish(wid, mid)
        with pytest.raises(HTTPException) as denied:
            issue(wid, actor, mid, pid)
        assert denied.value.detail == 'escort_convoy_unavailable'
        assert issue(wid, actor, mid, pid, key=key) == granted
        assert issue(wid, actor, mid, pid, False).result['allowed'] is False


def test_native_scope_forgeries_and_legacy_source_cannot_issue_consent():
    for enabled in (False, True):
        with player() as owner, player() as peer:
            wid, _, pid, actor, mid = scenario(owner, peer, enabled=enabled)
            try:
                if not enabled:
                    with pytest.raises(HTTPException) as denied:
                        issue(wid, actor, mid, pid)
                    assert denied.value.detail == 'escort_not_active'
                    with sessions() as db:
                        world = db.scalar(select(World).where(World.id == wid).with_for_update())
                        clock, target = db.get(WorldClock, wid), db.get(Mission, mid)
                        clock.revision += 1
                        db.flush()
                        with pytest.raises(DBAPIError):
                            db.add(EscortPermit(id=uuid4(), world_id=wid, catalog_id=world.catalog_id,
                                convoy_mission_id=mid, convoy_kind=target.kind, owner_city_id=target.city_id,
                                owner_account_id=actor, provider_city_id=pid, provider_account_id=db.get(City, pid).account_id,
                                allowed=True, issued_us=target.started_us, revision=clock.revision))
                            db.flush()
                        db.rollback()
                    continue
                issue(wid, actor, mid, pid)
                with sessions() as db:
                    row = db.scalar(select(EscortPermit).where(EscortPermit.world_id == wid))
                    values = {column.name:getattr(row, column.name) for column in EscortPermit.__table__.columns}
                for change in [{'owner_account_id':uuid4()}, {'provider_account_id':uuid4()},
                        {'convoy_mission_id':uuid4()}, {'convoy_kind':'scout'}, {'issued_us':0}]:
                    with sessions() as db:
                        db.scalar(select(World).where(World.id == wid).with_for_update())
                        clock = db.get(WorldClock, wid)
                        clock.revision += 1
                        db.flush()
                        forged = {**values, 'id':uuid4(), 'revision':clock.revision, **change}
                        with pytest.raises(DBAPIError):
                            db.add(EscortPermit(**forged))
                            db.flush()
                        db.rollback()
            finally:
                finish(wid, mid)
    assert load_catalog('interception-1').escort is None
    assert catalog_id(load_catalog('civic-progression-1')) == '9918fb2752e4b0f5bbb761c330a4555cb20a6bfa7db2d3931da3c2494da4f9dc'


def test_concurrent_exact_convoy_grant_quota_and_hostile_revoke():
    with player() as owner, player() as peer, player() as third:
        wid, _, pid, actor, mid = scenario(owner, peer)
        joined = command(third, f'/{wid}/join', {'city_name':'Other escort provider', 'faction':'foundry'})
        assert joined.status_code == 200, joined.text
        from uuid import UUID
        third_city = UUID(joined.json()['result']['city_id'])
        discover(wid, owner, third_city)
        gate = Barrier(2)
        def reserve(provider):
            gate.wait(timeout=10)
            try:
                return issue(wid, actor, mid, provider), provider
            except HTTPException as error:
                return error.detail, provider
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(reserve, [pid, third_city]))
            assert sum(value == 'escort_permission_capacity' for value, _ in results) == 1
            winner = next(provider for value, provider in results if value != 'escort_permission_capacity')
            with sessions() as db:
                assert db.scalar(select(func.count()).select_from(EscortPermit).where(EscortPermit.world_id == wid)) == 1
                stranger = pid if winner == third_city else third_city
                outsider = db.get(City, stranger).account_id
                assert service.permissions(db, db.get(World, wid), outsider, 'incoming') == []
            assert act(owner, wid, winner, 'declare_war', 0).status_code == 200
            with sessions() as db:
                assert service.permitted(db, db.get(World, wid), db.get(Mission, mid), db.get(City, winner)) is None
            with pytest.raises(HTTPException) as denied:
                issue(wid, actor, mid, winner)
            assert denied.value.detail == 'escort_hostile_relation'
            assert issue(wid, actor, mid, winner, False).result['allowed'] is False
        finally:
            finish(wid, mid)


def test_same_city_explicit_consent_keeps_native_protection_and_ends_with_convoy():
    from app.diplomacy.protection import party
    from app.worlds.service import world_catalog
    with player() as owner, player() as peer:
        wid, cid, _, actor, mid = scenario(owner, peer)
        try:
            with sessions() as db:
                world, city = db.get(World, wid), db.get(City, cid)
                before = party(db, world, city, world_catalog(db, world)).protection
            issue(wid, actor, mid, cid)
            with sessions() as db:
                world, city = db.get(World, wid), db.get(City, cid)
                assert party(db, world, city, world_catalog(db, world)).protection == before
                assert service.permitted(db, world, db.get(Mission, mid), city).provider_account_id == actor
        finally:
            finish(wid, mid)
        with sessions() as db:
            assert service.permitted(db, db.get(World, wid), db.get(Mission, mid), db.get(City, cid)) is None


def test_strict_consent_boolean_and_catalog_dependency():
    with pytest.raises(ValidationError):
        service.SetEscortPermission(convoy_mission_id=uuid4(), provider_city_id=uuid4(), allowed=1)
    data = load_catalog('market-1').model_dump(exclude_unset=True)
    data['escort'] = {'algorithm':'escort-1', 'maximum_active_grants':1}
    with pytest.raises(ValidationError):
        Catalog.model_validate(data)
