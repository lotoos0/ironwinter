"""Actual hunger losses must refresh surviving support movement capabilities.

Source/initial mixed force/contact/clock/conserved shortage are explicit fixtures;
no attrition result or physical movement is mocked.
"""
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.database import sessions
from app.diplomacy.reinforcement_models import ReinforcementStation
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import save_stock, stock_state
from app.exploration.missions import Mission
from app.military.models import UnitLedger, UnitStack
from app.worlds.models import World
from tests.test_city import player
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_dispatch import scenario
from tests.test_reinforcement_runtime import send


def test_actual_hunger_loss_of_last_fuel_unit_removes_slowdown_for_surviving_infantry():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, actor, body = scenario(operator, host, provider, force=1, unit='ember_troopers')
        with sessions.begin() as db:
            db.scalar(select(World).where(World.id == wid).with_for_update())
            db.add(UnitStack(world_id=wid, army_id=body.army_id, unit='frost_riflemen', count=5, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=body.army_id, unit='frost_riflemen', delta=5,
                reason='survivor_force_fixture', correlation_id=uuid4(), game_us=0))
        result = send(wid, actor, body, uuid4())
        mid = UUID(result.result['mission_id'])
        with sessions() as db:
            trip = db.get(Mission, mid)
            plan = decode(trip)
            arrival = trip.started_us+sum(plan.durations_us[:plan.turn_index])
        at(wid, arrival)
        with sessions.begin() as db:
            db.scalar(select(World).where(World.id == wid).with_for_update())
            trip = db.get(Mission, mid)
            stock = stock_state(trip, plan)
            assert stock.fuel_rate > 0
            original_capacity = stock.cargo_milli
            for resource, amount in trip.supplies.items():
                stock.abandoned[resource] = stock.abandoned.get(resource, 0)+amount
            trip.supplies = {'food': 0, 'fuel': 0}
            save_stock(trip, stock)
        expiry = arrival+3600_000_000
        at(wid, expiry)
        try:
            with sessions() as db:
                trip = db.get(Mission, mid)
                stock = stock_state(trip, decode(trip))
                assert db.get(UnitStack, (wid, body.army_id, 'ember_troopers')).count == 0
                assert db.get(UnitStack, (wid, body.army_id, 'frost_riflemen')).count == 5
                assert stock.fuel_rate == 0 and not stock.slow
                assert 0 < stock.cargo_milli < original_capacity
                assert sum(trip.supplies.values()) <= stock.cargo_milli * Q
                assert trip.status == 'returning'
                assert trip.due_us == expiry+decode(trip).durations_us[0]
                assert db.get(ReinforcementStation, (wid, mid)).outcome == 'expired'
                assert db.scalar(select(func.sum(UnitLedger.delta)).where(UnitLedger.world_id == wid,
                    UnitLedger.correlation_id == mid, UnitLedger.unit == 'ember_troopers',
                    UnitLedger.reason == 'mission_attrition')) == -1
        finally:
            finish(wid, mid)
        with sessions() as db:
            assert db.get(Mission, mid).status == 'completed'
            assert db.get(UnitStack, (wid, body.army_id, 'frost_riflemen')).count == 5
