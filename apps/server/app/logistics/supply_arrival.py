"""One physical handover at an exact shared-world recipient/courier boundary."""
from sqlalchemy.orm import Session

from app.commanders.loot_persistence import carried_bulk
from app.cities.models import City
from app.content import Catalog
from app.diplomacy import supply_permissions
from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q, ceil_div
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import save_stock, stock_state
from app.exploration.missions import Mission
from app.logistics.disruption import waiting_since
from app.logistics.supply import exchange
from app.logistics.supply_models import SupplyDelivery
from app.logistics.patrol_supply import active_window, remaining_us
from app.logistics import reinforcement_supply
from app.worlds.models import World


def delivery(db: Session, world: World, mission: Mission) -> SupplyDelivery:
    row = db.get(SupplyDelivery, mission.id)
    if row is None or (row.world_id, row.catalog_id, row.city_id, row.account_id) != (
            world.id, world.catalog_id, mission.city_id, mission.account_id):
        raise RuntimeError('Field courier has no correctly scoped supply order')
    return row


def close(db: Session, world: World, mission: Mission, outcome: str) -> None:
    if mission.kind != 'field_supply':
        return
    row = delivery(db, world, mission)
    if row.outcome == 'pending':
        row.outcome, row.settled_us = outcome, mission.settled_us


def arrive(db: Session, world: World, catalog: Catalog, courier: Mission) -> None:
    if catalog.field_supply is None:
        raise RuntimeError('Field courier has no immutable supply rules')
    row = delivery(db, world, courier)
    if row.outcome != 'pending':
        raise RuntimeError('Field courier attempted to repeat its handover')
    now = courier.settled_us
    target = db.get(Mission, row.recipient_id)
    supplier = db.get(City, courier.city_id)
    if (target is None or now != row.meeting_us or target.status == 'completed'
            or target.settled_us != now or target.step != row.recipient_step
            or (target.world_id, target.city_id, target.account_id, target.catalog_id) != (
                world.id, row.recipient_city_id, row.recipient_account_id, world.catalog_id)
            or supplier is None or not supply_permissions.allowed(db, world, target, supplier)
            or target.recall_requested_us is not None
            or (target.return_plan_hash or target.plan_hash) != row.recipient_plan_hash):
        close(db, world, courier, 'missed')
        courier.outcome = 'field_supply_missed'
        return
    if target.kind == 'reinforce':
        from app.diplomacy.reinforcements import owned
        owned(db, world, catalog, target)
    plan = decode(target)
    patrol = active_window(db, world, catalog, target)
    station = reinforcement_supply.active_window(db, world, catalog, target)
    if ((row.recipient_phase == 'reinforcement' and (station is None or station.expires_us is None
            or now >= station.expires_us or (station.arrived_us, station.expires_us) !=
                (row.reinforcement_arrived_us, row.reinforcement_expires_us)))
            or (row.recipient_phase == 'moving' and station is not None)):
        close(db, world, courier, 'missed')
        courier.outcome = 'field_supply_missed'
        return
    if row.recipient_phase == 'patrol' and (patrol is None or patrol.expires_us is None or now >= patrol.expires_us
            or (patrol.arrived_us, patrol.expires_us) != (row.patrol_arrived_us, row.patrol_expires_us)):
        close(db, world, courier, 'missed')
        courier.outcome = 'field_supply_missed'
        return
    if plan.points[target.step] != (row.x, row.y):
        close(db, world, courier, 'missed')
        courier.outcome = 'field_supply_missed'
        return
    goods = {r: v for r, v in courier.loot.items() if v}
    if not goods:
        close(db, world, courier, 'lost')
        courier.outcome = 'field_supply_lost'
        return
    stock, supplies = stock_state(target, plan), dict(target.supplies)
    remaining = max(0, target.due_us-now)+sum(plan.durations_us[target.step+1:])*(2 if stock.slow else 1)
    if patrol is not None:
        remaining = remaining_us(db, world, catalog, target, patrol, now, slow=stock.slow)
    elif station is not None:
        remaining = remaining_us(db, world, catalog, target, station, now, slow=stock.slow)
    # Do not overfill a fully provisioned army simply to route supplies home.
    offered = {r: min(goods.get(r, 0), max(0, ceil_div(rate*remaining*FACTOR-supplies[r], Q)))
        for r, rate in [('food', stock.food_rate), ('fuel', stock.fuel_rate)]}
    accepted = {}
    if any(offered.values()):
        occupied = sum(target.loot.values())+carried_bulk(target, catalog)
        accepted = {r: v for r, v in exchange(offered, supplies, stock.cargo_milli, occupied).items() if v}
    row.accepted = accepted
    close(db, world, courier, 'delivered' if accepted else 'full')
    courier.outcome = 'field_supply_delivered' if accepted else 'field_supply_full'
    courier.loot = {r: v-accepted.get(r, 0) for r, v in goods.items() if v > accepted.get(r, 0)}
    target.supplies = supplies
    if accepted.get('fuel', 0) and stock.slow:
        stock.slow = False
        # A new physical leg began at this same recipient boundary. A restored
        # fuel supply may remove its shortage penalty; no elapsed leg is erased.
        if patrol is None and station is None and waiting_since(target) is None:
            target.due_us = now+plan.durations_us[target.step]
    save_stock(target, stock)
