"""Rollback-only survivor/cargo boundary, not a fabricated battle outcome.

Source/initial force/contact/clock and carried-stock boundary are explicit.
All composition/stock changes below roll back before ordinary physical return.
"""
from uuid import UUID, uuid4

from sqlalchemy import select

from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import refresh_rates, stock_state
from app.exploration.missions import Mission
from app.military.models import UnitStack
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_city import player
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_dispatch import scenario
from tests.test_reinforcement_runtime import send


def test_survivor_capacity_fits_rations_first_and_updates_speed_after_fuel_is_abandoned():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, actor, body = scenario(operator, host, provider, force=5, unit='supply_crawler')
        mid = UUID(send(wid, actor, body, uuid4()).result['mission_id'])
        with sessions() as db:
            trip = db.get(Mission, mid)
            plan = decode(trip)
            arrival = trip.started_us+sum(plan.durations_us[:plan.turn_index])
        at(wid, arrival)
        try:
            with sessions() as db:
                world = db.scalar(select(World).where(World.id == wid).with_for_update())
                trip, catalog = db.get(Mission, mid), world_catalog(db, world)
                stock = stock_state(trip, plan)
                old_capacity = stock.cargo_milli
                # Valid full pre-loss capacity, constructed only inside this
                # rolled-back component boundary. No goods are persisted.
                new_capacity = old_capacity//5
                before = {'food': new_capacity*Q, 'fuel': (old_capacity-new_capacity)*Q}
                trip.supplies, stock.slow = before, False
                abandoned = dict(stock.abandoned)
                db.get(UnitStack, (wid, body.army_id, 'supply_crawler')).count = 1
                db.flush()
                assert refresh_rates(db, world, catalog, trip, stock) == 1
                assert stock.cargo_milli == new_capacity
                assert trip.supplies == {'food': new_capacity*Q, 'fuel': 0}
                assert stock.fuel_rate > 0 and stock.slow
                for resource, amount in before.items():
                    assert amount == trip.supplies[resource]+stock.abandoned.get(resource, 0)-abandoned.get(resource, 0)
                fitted, discarded = dict(trip.supplies), dict(stock.abandoned)
                assert refresh_rates(db, world, catalog, trip, stock) == 1
                assert trip.supplies == fitted and stock.abandoned == discarded
                db.rollback()
            with sessions() as db:
                assert db.get(UnitStack, (wid, body.army_id, 'supply_crawler')).count == 5
        finally:
            finish(wid, mid)
