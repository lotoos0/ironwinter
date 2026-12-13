"""Private integration before preview activation; explicit owned-army boundary fixtures."""
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError

from app.cities.models import City, Ledger
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import replan_city
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import save_stock, stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.logistics import supply_service
from app.logistics.supply_models import SupplyDelivery
from app.logistics.supply_schemas import DispatchSupply
from app.military.models import Army, UnitStack
from app.weather.engine import HOUR_US
from app.worlds.models import World, WorldClock
from app.worlds.service import execute_command, visible_world, world_catalog
from tests.test_city import admin_command, command, player
from tests.test_market_api import tick


def setup(operator, owner, peer, *, enabled=True, target_unit='frost_riflemen', ruleset='field-supply-1'):
    # Real explicitly selected snapshot; no cheap rules. Explicit army fixtures
    # below test timeline boundaries, not normal research/training acquisition.
    with patch('app.worlds.service.secrets.randbits', return_value=46):
        made = admin_command(operator, '/worlds', {'name': 'Field supply boundary', 'mode': 'public',
            'ruleset': ruleset if enabled else 'rail-1', 'reason': 'Isolated field-supply boundary integration'})
    assert made.status_code == 201, made.text
    wid = UUID(made.json()['world_id'])
    with sessions.begin() as db:
        clock = db.get(WorldClock, wid)
        clock.game_us, clock.paused = 0, True
    for client, name in [(owner, 'Field Supplier'), (peer, 'Unrelated Player')]:
        joined = command(client, f'/{wid}/join', {'city_name': name, 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
    with sessions.begin() as db:
        city = db.scalar(select(City).where(City.world_id == wid, City.name == 'Field Supplier'))
        world, catalog = db.get(World, wid), world_catalog(db, db.get(World, wid))
        position = db.get(CityPosition, (wid, city.id))
        ids = []
        for unit in [target_unit, 'scout_balloon']:
            army = Army(id=uuid4(), world_id=wid, city_id=city.id, account_id=city.account_id,
                name='Boundary '+unit, kind='field', status='stationed')
            db.add(army)
            db.flush()
            db.add(UnitStack(world_id=wid, army_id=army.id, unit=unit, count=1, wound_milli=0))
            ids.append(army.id)
        db.flush()
        replan_city(db, world, city, catalog)
        cid, owner_id = city.id, city.account_id
        destination = (position.x+(5 if position.x < 240 else -5), position.y)
    target = command(owner, f'/{wid}/missions/scout', {'army_id': str(ids[0]), 'x': destination[0], 'y': destination[1]})
    assert target.status_code == 200, target.text
    target_id = UUID(target.json()['result']['mission_id'])
    return wid, cid, owner_id, target_id, ids[1]


def send(wid, owner_id, body, key=None):
    key = key or uuid4()
    with sessions() as db:
        result = execute_command(db, owner_id, key, ['field-supply', str(wid), body.model_dump(mode='json')],
            lambda: supply_service.dispatch(db, visible_world(db, wid, owner_id, lock=True), owner_id, key, body))
        return UUID(result.result['mission_id'])


def advance_to(wid, at_us):
    with sessions() as db:
        now = db.get(WorldClock, wid).game_us
    tick(wid, max(0, (at_us-now+999999)//1000000))


def empty_target_rations(target_id):
    with sessions.begin() as db:
        mission = db.get(Mission, target_id)
        stock = stock_state(mission, decode(mission))
        stock.abandoned['food'] = stock.abandoned.get('food', 0)+mission.supplies['food']
        mission.supplies = {**mission.supplies, 'food': 0}
        save_stock(mission, stock)


def test_real_handover_is_after_actual_recipient_step_and_once_only_with_physical_return():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, owner_id, target_id, courier = setup(operator, owner, peer)
        empty_target_rations(target_id)  # Explicit shortage boundary, no retrospective healing.
        body = DispatchSupply(army_id=courier, recipient_id=target_id, goods={'food': 1000})
        with sessions() as db:
            quote = supply_service.quote(db, db.get(World, wid), owner_id, body)
            assert not db.dirty and not db.new
        key = uuid4()
        # Force the courier UUID before the recipient: ordering must come from
        # the explicit event rule, not lucky random primary-key order.
        with patch('app.logistics.supply_service.uuid5', return_value=UUID(int=target_id.int-1)):
            mid = send(wid, owner_id, body, key)
        assert mid.int < target_id.int
        assert send(wid, owner_id, body, key) == mid
        with sessions() as db:
            from app.diplomacy.escort_permissions import transport
            world = db.get(World, wid)
            assert transport(db, world, db.get(Mission, mid))
            assert not transport(db, world, db.get(Mission, target_id))
            row = db.get(SupplyDelivery, mid)
            assert row.outcome == 'pending' and not row.accepted
            assert db.get(Mission, target_id).supplies['food'] == 0
            assert row.meeting_us == quote.meeting_us
        advance_to(wid, quote.meeting_us-1000000)
        with sessions() as db:
            assert db.get(SupplyDelivery, mid).outcome == 'pending'
            assert db.get(Mission, target_id).step < quote.recipient_step
        advance_to(wid, quote.meeting_us)
        with sessions() as db:
            row, target, mission = db.get(SupplyDelivery, mid), db.get(Mission, target_id), db.get(Mission, mid)
            assert row.outcome == 'delivered' and row.settled_us == row.meeting_us
            accepted = row.accepted['food']
            assert 0 < accepted <= 1000
            assert target.step == row.recipient_step and target.supplies['food'] == accepted*Q
            assert stock_state(target, decode(target)).hungry_us > 0
            assert mission.loot.get('food', 0)+accepted == 1000
            assert mission.status == 'returning'
            home = mission.started_us+decode(mission).duration_us
            original_receipt = dict(row.accepted)
        advance_to(wid, home)
        tick(wid, 0)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status == 'completed' and db.get(Army, courier).status == 'stationed'
            assert mission.delivered.get('food', 0) == (1000-accepted)*Q
            assert db.get(SupplyDelivery, mid).accepted == original_receipt
            reserved = dict(db.execute(select(Ledger.resource, func.sum(Ledger.delta)).where(
                Ledger.correlation_id == mid, Ledger.reason == 'field_supply_reservation').group_by(Ledger.resource)).all())
            assert reserved == {'food': -(1000+quote.cost['food']), 'fuel': -quote.cost['fuel']}


@pytest.mark.parametrize('change', ['target_recall', 'courier_recall', 'courier_loss', 'full'])
def test_changed_or_unavailable_receiver_never_gets_remote_supply(change):
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, owner_id, target_id, courier = setup(operator, owner, peer)
        body = DispatchSupply(army_id=courier, recipient_id=target_id, goods={'food': 1000})
        mid = send(wid, owner_id, body)
        if change in {'target_recall', 'courier_recall'}:
            which = target_id if change == 'target_recall' else mid
            result = command(owner, f'/{wid}/missions/{which}/recall', {})
            assert result.status_code == 200, result.text
        if change == 'courier_loss':
            with sessions.begin() as db:
                mission = db.get(Mission, mid)
                stock = stock_state(mission, decode(mission))
                stock.hungry_us = HOUR_US
                stock.abandoned['food'] = mission.supplies['food']
                mission.supplies = {**mission.supplies, 'food': 0}
                save_stock(mission, stock)
        with sessions() as db:
            due = db.get(SupplyDelivery, mid).meeting_us
        advance_to(wid, due)
        with sessions() as db:
            row, mission = db.get(SupplyDelivery, mid), db.get(Mission, mid)
            expected = {'target_recall': 'missed', 'courier_recall': 'recalled', 'courier_loss': 'lost', 'full': 'full'}[change]
            assert row.outcome == expected and not row.accepted
            if change != 'courier_loss':
                assert mission.loot == {'food': 1000}
                home = (mission.recalled_us or mission.started_us)+decode(mission).duration_us
            else:
                assert mission.status == 'completed' and mission.outcome == 'destroyed'
                return
        advance_to(wid, home)
        with sessions() as db:
            assert db.get(Mission, mid).delivered['food'] == 1000*Q


def test_owner_scope_and_immutable_meeting_and_settlement_are_enforced():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, owner_id, target_id, courier = setup(operator, owner, peer)
        body = DispatchSupply(army_id=courier, recipient_id=target_id, goods={'food': 1000})
        with sessions() as db:
            peer_id = db.scalar(select(City.account_id).where(City.world_id == wid, City.name == 'Unrelated Player'))
            with pytest.raises(HTTPException) as denied:
                supply_service.quote(db, db.get(World, wid), peer_id, body)
            assert denied.value.status_code == 404
        mid = send(wid, owner_id, body)
        with pytest.raises(DBAPIError):
            with sessions.begin() as db:
                db.get(SupplyDelivery, mid).x += 1
        with sessions() as db:
            due = db.get(SupplyDelivery, mid).meeting_us
        advance_to(wid, due)
        with pytest.raises(DBAPIError):
            with sessions.begin() as db:
                db.get(SupplyDelivery, mid).accepted = {'food': 1000000}


def test_fuel_handover_removes_only_the_new_leg_shortage_penalty():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, owner_id, target_id, courier = setup(operator, owner, peer, target_unit='supply_crawler')
        with sessions.begin() as db:
            target = db.get(Mission, target_id)
            stock = stock_state(target, decode(target))
            stock.abandoned['fuel'] = target.supplies['fuel']
            target.supplies = {**target.supplies, 'fuel': 0}
            save_stock(target, stock)
        mid = send(wid, owner_id, DispatchSupply(army_id=courier, recipient_id=target_id, goods={'fuel': 1000}))
        with sessions() as db:
            meeting = db.get(SupplyDelivery, mid).meeting_us
        advance_to(wid, meeting)
        with sessions() as db:
            target, row = db.get(Mission, target_id), db.get(SupplyDelivery, mid)
            assert row.outcome == 'delivered' and row.accepted['fuel'] > 0
            assert target.supplies['fuel'] == row.accepted['fuel']*Q
            assert not stock_state(target, decode(target)).slow
            assert target.due_us == meeting+decode(target).durations_us[target.step]


def test_two_same_time_couriers_cannot_duplicate_recipient_demand():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, owner_id, target_id, first = setup(operator, owner, peer)
        empty_target_rations(target_id)
        with sessions.begin() as db:
            second = Army(id=uuid4(), world_id=wid, city_id=cid, account_id=owner_id,
                name='Second boundary courier', kind='field', status='stationed')
            db.add(second)
            db.flush()
            db.add(UnitStack(world_id=wid, army_id=second.id, unit='scout_balloon', count=1, wound_milli=0))
            second_id = second.id
        mids = [send(wid, owner_id, DispatchSupply(army_id=army, recipient_id=target_id, goods={'food': 1000}))
            for army in [first, second_id]]
        with sessions() as db:
            meeting = db.get(SupplyDelivery, mids[0]).meeting_us
            assert db.get(SupplyDelivery, mids[1]).meeting_us == meeting
        advance_to(wid, meeting)
        with sessions() as db:
            rows = [db.get(SupplyDelivery, mid) for mid in mids]
            assert sorted(row.outcome for row in rows) == ['delivered', 'full']
            total = sum(row.accepted.get('food', 0) for row in rows)
            assert 0 < total <= 1000
            assert db.get(Mission, target_id).supplies['food'] == total*Q
