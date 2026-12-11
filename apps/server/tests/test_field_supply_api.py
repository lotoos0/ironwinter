"""Authenticated field delivery HTTP/visibility/rollback gates, preview still unactivated."""
import json
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.content import catalog_id, load_catalog
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q, Trace, change_stock
from app.economy.persistence import load_state, save_state
from app.exploration.missions import Mission
from app.logistics.supply_models import SupplyDelivery
from app.military.models import Army
from app.worker import process_world
from app.worlds.models import World, WorldClock
from tests.test_city import command, player
from tests.test_field_supply_service import advance_to, empty_target_rations, setup


def params(target, courier, goods=None):
    return {'army_id': str(courier), 'recipient_id': str(target), 'goods': json.dumps(goods or {'food': 1000})}


def test_http_supply_is_scoped_authenticated_idempotent_and_exposes_only_own_receipt():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, owner_id, target, courier = setup(operator, owner, peer)
        empty_target_rations(target)
        path = f'/api/v1/worlds/{wid}/missions/supply-quote'
        assert peer.get(path, params=params(target, courier)).status_code == 404
        quote = owner.get(path, params=params(target, courier))
        assert quote.status_code == 200, quote.text
        body = {'army_id': str(courier), 'recipient_id': str(target), 'goods': {'food': 1000}}
        denied = owner.post(f'/api/v1/worlds/{wid}/missions/supply', json=body,
            headers={'Idempotency-Key': str(uuid4()), 'X-CSRF-Token': 'invalid'})
        assert denied.status_code == 403
        key = uuid4()
        sent = command(owner, f'/{wid}/missions/supply', body, key)
        assert sent.status_code == 200, sent.text
        assert command(owner, f'/{wid}/missions/supply', body, key).json() == sent.json()
        mid = UUID(sent.json()['result']['mission_id'])
        rows = owner.get(f'/api/v1/worlds/{wid}/missions').json()
        own = next(row for row in rows if row['id'] == str(mid))
        receipt = own['field_supply']
        assert receipt['recipient_id'] == str(target) and receipt['outcome'] == 'pending'
        assert receipt['recipient_phase'] == 'moving' and receipt['patrol_expires_us'] is None
        assert quote.json()['recipient_phase'] == 'moving' and quote.json()['patrol_expires_us'] is None
        assert not receipt['accepted_milli']
        assert not peer.get(f'/api/v1/worlds/{wid}/missions').json()
        city = owner.get(f'/api/v1/worlds/{wid}/city').json()
        assert city['field_supply_available']
        assert city['field_supply_rules'] == load_catalog('field-supply-1').field_supply.model_dump()
        advance_to(wid, quote.json()['meeting_us'])
        own = next(row for row in owner.get(f'/api/v1/worlds/{wid}/missions').json() if row['id'] == str(mid))
        assert own['field_supply']['outcome'] == 'delivered'
        assert own['field_supply']['accepted_milli']['food'] > 0
        assert set(own['field_supply']) == {'recipient_id', 'recipient_step', 'target', 'meeting_us',
            'goods_milli', 'accepted_milli', 'outcome', 'settled_us', 'recipient_phase', 'patrol_expires_us', 'reinforcement_expires_us'}
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(SupplyDelivery).where(SupplyDelivery.world_id == wid)) == 1


def test_strict_goods_revision_and_stock_failures_never_deploy_or_charge():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, owner_id, target, courier = setup(operator, owner, peer)
        path = f'/api/v1/worlds/{wid}/missions/supply-quote'
        for goods in [{'food': True}, {'steel': 1}, {'fuel': -1}, {'food': 0}]:
            assert owner.get(path, params=params(target, courier, goods)).status_code == 422
        oversized = params(target, courier)
        oversized['goods'] = 'x'*129
        assert owner.get(path, params=oversized).status_code == 422
        result = command(owner, f'/{wid}/missions/supply', {'army_id': str(courier), 'recipient_id': str(target),
            'goods': {'food': 1000}, 'expected_revision': 0})
        assert result.status_code == 409 and result.json()['detail'] == 'revision_conflict'
        # Explicit source-stock boundary; a normal starter has much more than
        # twelve whole food units, so a small courier cannot exhaust it normally.
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            from app.cities.models import City
            from app.worlds.service import world_catalog
            city, catalog = db.get(City, cid), world_catalog(db, world)
            state, trace = load_state(db, world, city, catalog), Trace()
            change_stock(state, 'food', -state.stocks['food'], 'test_stock_boundary', trace)
            save_state(db, world, city, catalog, state, trace)
        result = command(owner, f'/{wid}/missions/supply', {'army_id': str(courier), 'recipient_id': str(target),
            'goods': {'food': 12000}})
        assert result.status_code == 409 and result.json()['detail'] == 'mission_insufficient_supplies'
        with sessions() as db:
            assert db.get(Army, courier).status == 'stationed'
            assert db.scalar(select(func.count()).select_from(SupplyDelivery).where(SupplyDelivery.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(Mission).where(Mission.world_id == wid)) == 1


def test_old_worlds_have_no_supply_activation_and_default_hash_is_unchanged():
    assert catalog_id(load_catalog('civic-progression-1')) == '9918fb2752e4b0f5bbb761c330a4555cb20a6bfa7db2d3931da3c2494da4f9dc'
    assert catalog_id(load_catalog('rail-1')) == '8903e1f69d6113008ed4ce37679b9b0ed5939007946191e7c3930b1c461a6b98'
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, owner_id, target, courier = setup(operator, owner, peer, enabled=False)
        result = owner.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params(target, courier))
        assert result.status_code == 409 and result.json()['detail'] == 'field_supply_not_active'
        assert not owner.get(f'/api/v1/worlds/{wid}/city').json()['field_supply_available']


def test_handover_failure_rolls_back_both_missions_and_receipt_then_worker_retries_once():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, owner_id, target, courier = setup(operator, owner, peer)
        empty_target_rations(target)
        result = command(owner, f'/{wid}/missions/supply', {'army_id': str(courier),
            'recipient_id': str(target), 'goods': {'food': 1000}})
        assert result.status_code == 200, result.text
        mid = UUID(result.json()['result']['mission_id'])
        with sessions.begin() as db:
            db.get(WorldClock, wid).game_us = db.get(SupplyDelivery, mid).meeting_us
        with patch('app.logistics.supply_arrival.save_stock', side_effect=RuntimeError('handover interrupted')):
            with pytest.raises(RuntimeError, match='handover interrupted'):
                process_world(wid)
        with sessions() as db:
            row = db.get(SupplyDelivery, mid)
            assert row.outcome == 'pending' and not row.accepted
            assert db.get(Mission, target).supplies['food'] == 0
            assert db.get(Mission, mid).loot == {'food': 1000}
        process_world(wid)
        process_world(wid)
        with sessions() as db:
            row = db.get(SupplyDelivery, mid)
            assert row.outcome == 'delivered'
            assert db.get(Mission, target).supplies['food'] == row.accepted['food']*Q
