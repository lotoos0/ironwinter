from unittest.mock import patch

import pytest
from sqlalchemy import func, select

from app.commanders import persistence
from app.commanders.loot_persistence import read
from app.commanders.models import EquipmentLedger, EquipmentStock
from app.database import sessions
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import save_stock, stock_state
from app.exploration.missions import Mission
from app.weather.engine import HOUR_US
from tests.test_city import command, player
from tests.test_commanders_api import acquire, listing
from tests.test_expeditions import advance_to, attack, discovered


def expedition(operator, *, ruleset="equipment-1"):
    with patch('app.worlds.service.secrets.randbits', return_value=46):
        wid, cid, aid, camp = discovered(operator, ruleset=ruleset)
    mid = attack(operator, wid, aid, camp)
    with sessions() as db:
        route = db.get(Mission, mid)
        plan = decode(route)
        arrival = route.started_us + sum(plan.durations_us[:plan.turn_index])
        home = route.started_us + plan.duration_us
    advance_to(wid, arrival)
    with sessions() as db:
        route = db.get(Mission, mid)
        assert route.outcome == 'victory' and route.status == 'returning'
        cargo = read(route)
        assert cargo.carried['field_rifle'] == 1 and not cargo.delivered
        assert db.get(EquipmentStock, (wid, cid, 'field_rifle')) is None
        assert db.scalar(select(func.count()).select_from(EquipmentLedger).where(EquipmentLedger.correlation_id == mid)) == 0
    return wid, cid, mid, home, cargo.carried


def test_actual_expedition_equipment_waits_for_return_and_rollback_retry_delivers_once(monkeypatch):
    with player(admin=True) as operator, player(admin=True) as stranger:
        wid, cid, mid, home, carried = expedition(operator)
        own_view = operator.get(f'/api/v1/worlds/{wid}/missions').json()
        assert next(m for m in own_view if m['id'] == str(mid))['equipment_cargo']['carried'] == carried
        assert stranger.get(f'/api/v1/worlds/{wid}/missions').status_code == 404
        original = persistence.save_inventory

        def interrupted(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError('interrupted equipment delivery')

        monkeypatch.setattr(persistence, 'save_inventory', interrupted)
        with pytest.raises(RuntimeError, match='interrupted equipment delivery'):
            advance_to(wid, home)
        with sessions() as db:
            assert read(db.get(Mission, mid)).carried == carried
            assert db.get(Mission, mid).status == 'returning'
            assert db.get(EquipmentStock, (wid, cid, 'field_rifle')) is None
            assert db.scalar(select(func.count()).select_from(EquipmentLedger).where(EquipmentLedger.correlation_id == mid)) == 0
        monkeypatch.setattr(persistence, 'save_inventory', original)
        advance_to(wid, home)
        with sessions() as db:
            route = db.get(Mission, mid)
            assert route.status == 'completed' and not read(route).carried
            assert read(route).delivered == carried
            entries = list(db.scalars(select(EquipmentLedger).where(EquipmentLedger.correlation_id == mid)))
            assert {e.item: e.delta for e in entries} == carried
        advance_to(wid, home)
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(EquipmentLedger).where(EquipmentLedger.correlation_id == mid)) == len(carried)
        candidate = min(listing(operator, wid)['candidates'], key=lambda c: c['credits_milli'])
        assert acquire(operator, wid, candidate['id']).status_code == 200
        equipped = command(operator, f'/{wid}/commanders/change',
            {'commander_id': candidate['id'], 'action': 'equip', 'item': 'field_rifle'})
        assert equipped.status_code == 200, equipped.text
        assert listing(operator, wid)['inventory']['field_rifle'] == 0


def test_earned_equipment_is_lost_with_real_returning_army_attrition():
    with player(admin=True) as operator:
        wid, cid, mid, _, carried = expedition(operator)
        with sessions.begin() as db:
            route = db.get(Mission, mid)
            stock = stock_state(route, decode(route))
            # Explicit adversarial hunger fixture; loot was earned normally above.
            stock.hungry_us = 10 * HOUR_US
            route.supplies = {'food': 0, 'fuel': 0}
            save_stock(route, stock)
            due = route.due_us
        advance_to(wid, due)
        with sessions() as db:
            route = db.get(Mission, mid)
            assert route.status == 'completed' and route.outcome == 'destroyed'
            assert not read(route).carried and not read(route).delivered
            assert read(route).abandoned == carried
            assert db.get(EquipmentStock, (wid, cid, 'field_rifle')) is None


def test_full_city_item_store_does_not_duplicate_or_overflow_earned_return():
    with player(admin=True) as operator:
        wid, cid, mid, home, _ = expedition(operator)
        with sessions.begin() as db:
            # Saturation fixture tests storage, not a production item grant route.
            route = db.get(Mission, mid)
            db.add(EquipmentStock(world_id=wid, city_id=cid, account_id=route.account_id,
                                  item='field_rifle', count=10000))
        advance_to(wid, home)
        with sessions() as db:
            cargo = read(db.get(Mission, mid))
            assert cargo.abandoned['field_rifle'] == 1 and 'field_rifle' not in cargo.delivered
            assert db.get(EquipmentStock, (wid, cid, 'field_rifle')).count == 10000
