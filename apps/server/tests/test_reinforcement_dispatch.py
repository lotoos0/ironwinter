"""Actual internal paid launch; all accepted journeys are rolled back.

Source, seed46, initial force and remembered contact are explicit scenario boundaries.
No player endpoint, completed physical arrival or defensive combat is claimed.
"""
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.cities.models import Balance, City, Ledger
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy import reinforcement_dispatch as service
from app.diplomacy.reinforcement_models import ReinforcementOrder, ReinforcementStation
from app.diplomacy.reinforcement_permissions import current
from app.exploration.missions import Mission
from app.military.models import Army, UnitLedger, UnitStack
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_reinforcement_permissions import change
from tests.test_relations_api import discover, setup


def scenario(operator, host, provider, *, force=5, maximum_orders=1, recipient_faction='foundry', interception=False,
             unit='frost_riflemen'):
    data = load_catalog('commander-capture-1').model_dump(exclude_unset=True)
    data['version'] = 'reinforcement-dispatch-fixture'
    data['reinforcement'] = {'algorithm': 'reinforcement-1', 'maximum_active_grants': 32,
        'maximum_active_orders': maximum_orders, 'maximum_station_seconds': 3600}
    if interception:
        data['version'] = 'reinforcement-field-fixture'
        data['interception'] = {'algorithm': 'interception-1', 'maximum_active_orders': 16,
            'maximum_patrol_seconds': 3600}
    with patch('app.worlds.service.load_catalog', return_value=Catalog.model_validate(data)), \
            patch('app.worlds.service.secrets.randbits', return_value=46):
        wid, (recipient, owner) = setup(operator, host, provider, ruleset='commander-capture-1',
            factions=(recipient_faction, 'foundry', 'foundry'))
    discover(wid, host, owner)
    aid = command(provider, f'/{wid}/armies', {'name': 'Reinforcement initial force'}).json()['result']['army_id']
    response = command(provider, f'/{wid}/city/survival', {'setting': 1, 'automation': True, 'reserve_hours': 1,
        'priorities': ['heating', 'food', 'industry', 'civic', 'construction', 'extraction']})
    assert response.status_code == 200, response.text
    with sessions.begin() as db:
        db.scalar(select(World).where(World.id == wid).with_for_update())
        db.add(UnitStack(world_id=wid, army_id=UUID(aid), unit=unit, count=force, wound_milli=0))
        db.flush()
        db.add(UnitLedger(world_id=wid, army_id=UUID(aid), unit=unit, delta=force,
            reason='reinforcement_force_fixture', correlation_id=uuid4(), game_us=0))
    change(wid, host, owner)
    with sessions() as db:
        permission = current(db, db.get(World, wid), recipient, owner)
        actor = db.get(City, owner).account_id
    body = service.ReinforcementCommand(army_id=UUID(aid), recipient_city_id=recipient,
        expected_permission_id=permission.id, station_seconds=3600, confirm_risk=True)
    return wid, owner, actor, body


def test_quote_is_read_only_without_hostile_policy_and_paid_launch_binds_native_ownership():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, actor, body = scenario(operator, host, provider)
        with sessions() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            city, catalog = db.get(City, cid), world_catalog(db, world)
            assert catalog.interception is None
            before = db.get(WorldClock, wid).revision
            recipient, permission, plan = service.plan(db, world, city, catalog, body, 0)
            short = service.plan(db, world, city, catalog, body.model_copy(update={'station_seconds': 0}), 0)[2]
            assert plan.costs['food'] > short.costs['food']
            assert db.get(Army, body.army_id).status == 'stationed' and db.get(WorldClock, wid).revision == before
            result = service.dispatch(db, world, actor, uuid4(), body)
            mid = UUID(result.result['mission_id'])
            mission, order = db.get(Mission, mid), db.get(ReinforcementOrder, (wid, mid))
            assert mission.kind == 'reinforce' and mission.status == 'outbound' and mission.step == 0
            assert (mission.city_id, mission.account_id, mission.army_id) == (cid, actor, body.army_id)
            assert order.permission_id == permission.id and order.recipient_city_id == recipient.id
            assert order.plan_hash == mission.plan_hash and order.station_seconds == 3600
            assert db.get(Army, body.army_id).status == 'deployed'
            reserved = db.execute(select(Ledger.resource, func.sum(Ledger.delta), func.count()).where(
                Ledger.correlation_id == mid, Ledger.reason == 'mission_supply_reservation').group_by(Ledger.resource)).all()
            assert {r: (delta, count) for r, delta, count in reserved} == {r: (-n, 1) for r, n in plan.costs.items() if n}
            with pytest.raises(HTTPException) as denied:
                service.dispatch(db, world, actor, uuid4(), body)
            assert denied.value.detail == 'army_not_stationed'
            assert db.get(ReinforcementStation, (wid, mid)).arrived_us is None
            db.rollback()
        with sessions() as db:
            assert db.get(Mission, mid) is None and db.get(Army, body.army_id).status == 'stationed'


@pytest.mark.parametrize('mutation,code', [('confirm', 'reinforcement_confirmation_required'),
    ('permission', 'reinforcement_permission_changed'), ('duration', 'reinforcement_station_bounds')])
def test_invalid_acceptance_does_not_deploy_or_charge(mutation, code):
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, actor, body = scenario(operator, host, provider)
        changed = {'confirm': {'confirm_risk': False}, 'permission': {'expected_permission_id': uuid4()},
            'duration': {'station_seconds': 3601}}[mutation]
        with sessions() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            before = db.get(WorldClock, wid).revision
            with pytest.raises(HTTPException) as denied:
                service.dispatch(db, world, actor, uuid4(), body.model_copy(update=changed))
            assert denied.value.detail == code
            assert db.get(Army, body.army_id).status == 'stationed' and db.get(WorldClock, wid).revision == before
            assert db.scalar(select(func.count()).select_from(ReinforcementOrder).where(ReinforcementOrder.world_id == wid)) == 0


def test_regranted_consent_cannot_be_substituted_and_native_order_is_immutable():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, actor, body = scenario(operator, host, provider)
        change(wid, host, cid, False)
        change(wid, host, cid)
        with sessions() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            with pytest.raises(HTTPException) as denied:
                service.dispatch(db, world, actor, uuid4(), body)
            assert denied.value.detail == 'reinforcement_permission_changed'
            permission = current(db, world, body.recipient_city_id, cid)
            result = service.dispatch(db, world, actor, uuid4(), body.model_copy(update={'expected_permission_id': permission.id}))
            mid = UUID(result.result['mission_id'])
            for operation in ['UPDATE reinforcement_orders SET station_seconds=0', 'DELETE FROM reinforcement_orders']:
                with pytest.raises(DBAPIError):
                    with db.begin_nested():
                        db.execute(text(operation+' WHERE world_id=:world AND mission_id=:mission'), {'world': wid, 'mission': mid})
            assert db.get(ReinforcementOrder, (wid, mid)).station_seconds == 3600
            db.rollback()


def test_supply_failure_rolls_back_deployment_and_active_order_limit_preserves_first_reservation():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, actor, body = scenario(operator, host, provider)
        formed = command(provider, f'/{wid}/armies', {'name': 'Second reinforcement force'})
        assert formed.status_code == 200, formed.text
        second = UUID(formed.json()['result']['army_id'])
        with sessions() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            food = db.get(Balance, (wid, cid, 'food')).amount
            with pytest.raises(HTTPException) as denied:
                with db.begin_nested():
                    db.get(Balance, (wid, cid, 'food')).amount = 0
                    db.flush()
                    service.dispatch(db, world, actor, uuid4(), body)
            assert denied.value.detail == 'mission_insufficient_supplies'
            # Read PostgreSQL directly: economy writes use bulk updates, so a
            # rolled-back savepoint can leave this Session's cached ORM view.
            assert db.scalar(select(Balance.amount).where(Balance.world_id == wid,
                Balance.city_id == cid, Balance.resource == 'food')) == food
            db.rollback()
        # Actual failed commands end their transaction; use a fresh Session.
        with sessions() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            assert db.get(Army, body.army_id).status == 'stationed'
            assert db.get(Balance, (wid, cid, 'food')).amount == food
            # Explicit additional initial force, inside this rollback-only case.
            db.add(UnitStack(world_id=wid, army_id=second, unit='frost_riflemen', count=5, wound_milli=0))
            db.flush()
            first = service.dispatch(db, world, actor, uuid4(), body)
            mid = UUID(first.result['mission_id'])
            remaining = db.get(Balance, (wid, cid, 'food')).amount
            with pytest.raises(HTTPException) as denied:
                service.dispatch(db, world, actor, uuid4(), body.model_copy(update={'army_id': second}))
            assert denied.value.detail == 'reinforcement_order_capacity'
            assert db.get(Balance, (wid, cid, 'food')).amount == remaining
            assert db.get(Army, second).status == 'stationed'
            assert db.scalar(select(func.count()).select_from(ReinforcementOrder).where(ReinforcementOrder.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.correlation_id == mid, Ledger.resource == 'food', Ledger.reason == 'mission_supply_reservation')) == 1
            db.rollback()
