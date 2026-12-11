"""Physical support returns after explicit conserved fuel-shortage boundaries.

Source/initial vehicle/contact/clock/shortage are fixtures, not paid progression.
"""
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.database import sessions
from app.diplomacy.reinforcement_models import ReinforcementStation
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import save_stock, stock_state
from app.exploration.missions import Mission
from app.military.models import Army, UnitStack
from app.worlds.models import World
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_dispatch import scenario
from tests.test_reinforcement_runtime import send
from tests.test_patrol_supply import empty, waiting_patrol


@pytest.mark.parametrize('unit', ['supply_crawler', 'scout_balloon'])
@pytest.mark.parametrize('elapsed', [0, 600_000_000], ids=['immediate', 'elapsed-hold'])
def test_empty_fuel_support_return_is_slow_from_first_actual_leg(unit, elapsed):
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, actor, body = scenario(operator, host, provider, force=1, unit=unit)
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
            stock.abandoned['fuel'] = stock.abandoned.get('fuel', 0)+trip.supplies['fuel']
            trip.supplies = {**trip.supplies, 'fuel': 0}
            save_stock(trip, stock)
        departure = arrival+elapsed
        at(wid, departure)
        response = command(host, f'/{wid}/reinforcements/{mid}/dismiss', {})
        assert response.status_code == 200, response.text
        at(wid, departure)
        try:
            with sessions() as db:
                trip = db.get(Mission, mid)
                route = decode(trip)
                assert trip.status == 'returning' and trip.step == 0
                assert route.points[0] == plan.points[plan.turn_index]
                assert trip.due_us == departure+2*route.durations_us[0]
                assert trip.recall_requested_us is None
                assert db.get(ReinforcementStation, (wid, mid)).closed_us == departure
        finally:
            finish(wid, mid)
        with sessions() as db:
            trip = db.get(Mission, mid)
            assert trip.status == 'completed' and db.get(Army, trip.army_id).status == 'stationed'
            assert db.get(UnitStack, (wid, trip.army_id, unit)).count == 1


def test_immediate_empty_fuel_patrol_recall_also_slows_the_first_return_leg():
    from app.diplomacy.interception_models import InterceptionOrder
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, _, mid, _ = waiting_patrol(operator, owner, enemy, couriers=0, vehicle=True)
        empty(wid, mid, ('fuel',))
        with sessions() as db:
            departure = db.get(Mission, mid).settled_us
            target = db.get(InterceptionOrder, (wid, mid)).target_mission_id
        response = command(owner, f'/{wid}/missions/{mid}/recall', {})
        assert response.status_code == 200, response.text
        try:
            with sessions() as db:
                trip = db.get(Mission, mid)
                assert trip.status == 'returning'
                assert trip.due_us == departure+2*decode(trip).durations_us[0]
        finally:
            finish(wid, mid)
            finish(wid, target)
