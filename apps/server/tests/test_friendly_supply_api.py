"""Actual ordinary-player HTTP and physical boundaries on unactivated source v22.

Army/nearby-source/shortage fixtures isolate handover and consent, not paid
recruitment, natural city placement or final activation/browser acceptance.
"""
import json
import copy
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.cities.models import Balance
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.logistics.supply_models import SupplyDelivery
from app.main import app
from app.military.models import Army, UnitStack
from app.security import origin
from tests.test_city import command, player
from tests.test_field_supply_service import advance_to, empty_target_rations
from tests.test_supply_permissions import boundary


def courier_fixture(wid, cid, guest, actor):
    with sessions.begin() as db:
        home, supplier = db.get(CityPosition, (wid, cid)), db.get(CityPosition, (wid, guest))
        supplier.x, supplier.y = home.x, home.y+1
        army = Army(id=uuid4(), world_id=wid, city_id=guest, account_id=actor,
            name='Friendly boundary courier', kind='field', status='stationed')
        db.add(army)
        db.flush()
        db.add(UnitStack(world_id=wid, army_id=army.id, unit='scout_balloon', count=1, wound_milli=0))
        return army.id


def grant(owner, wid, target, guest, allowed=True, key=None):
    return command(owner, f'/{wid}/supply/permissions', {'recipient_id': str(target),
        'beneficiary_city_id': str(guest), 'allowed': allowed}, key)


def quote(peer, wid, target, courier):
    return peer.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params={
        'recipient_id': str(target), 'army_id': str(courier), 'goods': json.dumps({'food': 1000})})


@pytest.mark.parametrize('consent', ['keep', 'revoke', 'renew'])
def test_http_foreign_handover_or_revoked_physical_return_is_authorized_and_conserved(consent):
    revoke_after_dispatch = consent == 'revoke'
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, oid, target, guest, actor = boundary(operator, owner, peer)
        courier = courier_fixture(wid, cid, guest, actor)
        empty_target_rations(target)
        path = f'/api/v1/worlds/{wid}/supply'
        assert quote(peer, wid, target, courier).status_code == 404
        assert peer.get(path+'/recipients').json() == []
        key = uuid4()
        permitted = grant(owner, wid, target, guest, key=key)
        assert permitted.status_code == 200, permitted.text
        assert grant(owner, wid, target, guest, key=key).json() == permitted.json()
        permit_id = UUID(permitted.json()['result']['permission_id'])
        shared = peer.get(path+'/recipients').json()
        assert shared == [{'recipient_id': str(target), 'owner_city_id': str(cid), 'owner_city_name': 'Field Supplier'}]
        assert peer.get(path+'/recipients?offset=1&limit=1').json() == []
        assert not peer.get(f'/api/v1/worlds/{wid}/missions').json()
        planned = quote(peer, wid, target, courier)
        assert planned.status_code == 200, planned.text
        body = {'recipient_id': str(target), 'army_id': str(courier), 'goods': {'food': 1000}}
        key = uuid4()
        sent = command(peer, f'/{wid}/missions/supply', body, key)
        assert sent.status_code == 200, sent.text
        assert command(peer, f'/{wid}/missions/supply', body, key).json() == sent.json()
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            delivery = db.get(SupplyDelivery, mid)
            assert delivery.permission_id == permit_id and delivery.recipient_account_id == oid
            assert delivery.account_id == actor and not delivery.accepted
            at_home = db.get(Mission, mid).started_us+decode(db.get(Mission, mid)).duration_us
        with pytest.raises(DBAPIError) as protected, sessions.begin() as db:
            db.get(SupplyDelivery, mid).permission_id = None
            db.flush()
        assert 'immutable' in str(protected.value)
        if consent == 'keep':
            with pytest.raises(IntegrityError) as invalid, sessions.begin() as db:
                original = db.get(Mission, mid)
                values = {column.name: copy.deepcopy(getattr(original, column.name))
                    for column in Mission.__table__.columns}
                clone = Mission(**{**values, 'id': uuid4(), 'status': 'completed'})
                db.add(clone)
                db.flush()
                original_order = db.get(SupplyDelivery, mid)
                values = {column.name: copy.deepcopy(getattr(original_order, column.name))
                    for column in SupplyDelivery.__table__.columns}
                db.add(SupplyDelivery(**{**values, 'mission_id': clone.id, 'permission_id': uuid4()}))
                db.flush()
            assert invalid.value.orig.sqlstate == '23503'
            assert invalid.value.orig.diag.constraint_name == 'fk_supply_permission_target'
        if consent != 'keep':
            assert grant(owner, wid, target, guest, False).status_code == 200
            assert peer.get(path+'/recipients').json() == []
            assert quote(peer, wid, target, courier).status_code == 404
            # Retrying the original accepted command after revoke must return
            # its original receipt, never deploy/charge a second courier.
            assert command(peer, f'/{wid}/missions/supply', body, key).json() == sent.json()
            if consent == 'renew':
                renewed = grant(owner, wid, target, guest)
                assert renewed.status_code == 200 and renewed.json()['result']['permission_id'] != str(permit_id)
                assert peer.get(path+'/recipients').json() == shared
        advance_to(wid, planned.json()['meeting_us'])
        with sessions() as db:
            delivery = db.get(SupplyDelivery, mid)
            assert delivery.outcome == ('missed' if revoke_after_dispatch else 'delivered')
            accepted = delivery.accepted.get('food', 0)
            assert (accepted == 0) if revoke_after_dispatch else (accepted > 0)
            assert db.get(Mission, mid).loot.get('food', 0)+accepted == 1000
            assert delivery.permission_id == permit_id
        # A late revoke cannot reverse a completed handover.
        assert grant(owner, wid, target, guest, False).status_code == 200
        advance_to(wid, at_home)
        with sessions() as db:
            delivery, mission = db.get(SupplyDelivery, mid), db.get(Mission, mid)
            assert mission.status == 'completed' and delivery.accepted.get('food', 0) == accepted
            assert mission.delivered.get('food', 0) == (1000-accepted)*Q


def test_permission_http_authentication_csrf_origin_strict_inputs_and_party_privacy():
    with player(admin=True) as operator, player() as owner, player() as peer, player() as third:
        wid, cid, oid, target, guest, actor = boundary(operator, owner, peer)
        joined = command(third, f'/{wid}/join', {'city_name': 'Unrelated City', 'faction': 'foundry'})
        assert joined.status_code == 200
        path = f'/api/v1/worlds/{wid}/supply/permissions'
        body = {'recipient_id': str(target), 'beneficiary_city_id': str(guest), 'allowed': True}
        with TestClient(app, base_url=origin, headers={'origin': origin}) as anonymous:
            assert anonymous.get(path).status_code == 401
            assert anonymous.post(path, json=body, headers={'Idempotency-Key': str(uuid4())}).status_code == 401
        denied = owner.post(path, json=body, headers={'X-CSRF-Token': 'invalid', 'Idempotency-Key': str(uuid4())})
        assert denied.status_code == 403
        denied = owner.post(path, json=body, headers={'Origin': 'https://unrelated.invalid',
            'Idempotency-Key': str(uuid4())})
        assert denied.status_code == 403
        assert command(peer, f'/{wid}/supply/permissions', body).status_code == 404
        assert command(owner, f'/{wid}/supply/permissions', {**body, 'allowed': 'true'}).status_code == 422
        assert command(owner, f'/{wid}/supply/permissions', {**body, 'recipient_id': str(uuid4())}).status_code == 404
        response = grant(owner, wid, target, guest)
        assert response.status_code == 200, response.text
        outgoing = owner.get(path).json()
        assert outgoing == peer.get(path+'?direction=incoming').json()
        assert third.get(path+'?direction=incoming').json() == []
        assert third.get(f'/api/v1/worlds/{wid}/supply/recipients').json() == []
        assert owner.get(path+'?limit=51').status_code == 422
        assert owner.get(path+'?direction=all').status_code == 422
        with sessions() as db:
            snapshot = list(db.execute(select(Balance.city_id, Balance.resource, Balance.amount, Balance.residual)
                .where(Balance.world_id == wid).order_by(Balance.city_id, Balance.resource)))
        assert peer.get(f'/api/v1/worlds/{wid}/supply/recipients').status_code == 200
        with sessions() as db:
            assert list(db.execute(select(Balance.city_id, Balance.resource, Balance.amount, Balance.residual)
                .where(Balance.world_id == wid).order_by(Balance.city_id, Balance.resource))) == snapshot


def test_revoke_between_quote_and_dispatch_rejects_stale_plan_without_charging_or_deploying():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, oid, target, guest, actor = boundary(operator, owner, peer)
        courier = courier_fixture(wid, cid, guest, actor)
        assert grant(owner, wid, target, guest).status_code == 200
        assert quote(peer, wid, target, courier).status_code == 200
        assert grant(owner, wid, target, guest, False).status_code == 200
        with sessions() as db:
            balances = list(db.execute(select(Balance.resource, Balance.amount, Balance.residual)
                .where(Balance.world_id == wid, Balance.city_id == guest).order_by(Balance.resource)))
        rejected = command(peer, f'/{wid}/missions/supply', {'recipient_id': str(target),
            'army_id': str(courier), 'goods': {'food': 1000}})
        assert rejected.status_code == 404 and rejected.json()['detail'] == 'mission_not_found'
        with sessions() as db:
            assert db.get(Army, courier).status == 'stationed'
            assert not list(db.scalars(select(SupplyDelivery).where(SupplyDelivery.world_id == wid)))
            assert list(db.execute(select(Balance.resource, Balance.amount, Balance.residual)
                .where(Balance.world_id == wid, Balance.city_id == guest).order_by(Balance.resource))) == balances
