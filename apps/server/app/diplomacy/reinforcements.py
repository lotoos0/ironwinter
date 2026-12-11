"""Physical friendly arrival/wait/return on the existing per-world mission queue."""
from uuid import UUID

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, world_clock
from app.content import Catalog
from app.diplomacy.reinforcement_models import ReinforcementDismissal, ReinforcementOrder, ReinforcementStation
from app.diplomacy.reinforcement_permissions import permitted
from app.economy.kernel import replan_city
from app.economy.persistence import load_state
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import attrition, save_stock, stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.provisions import Provisions, consume_carried
from app.exploration.recall import turn_home
from app.exploration.travel import TravelPlan
from app.military.models import Army
from app.worlds.models import World

HOUR_US = 3600_000_000


def owned(db: Session, world: World, catalog: Catalog, mission: Mission) -> tuple[ReinforcementOrder, ReinforcementStation]:
    order = db.get(ReinforcementOrder, (world.id, mission.id))
    station = db.get(ReinforcementStation, (world.id, mission.id))
    if (catalog.reinforcement is None or order is None or station is None
            or (mission.world_id, mission.city_id, mission.account_id, mission.army_id, mission.catalog_id,
                mission.kind, mission.started_us, mission.plan_hash) != (world.id, order.city_id, order.account_id,
                    order.army_id, world.catalog_id, 'reinforce', order.issued_us, order.plan_hash)):
        raise RuntimeError('Reinforcement lost its owned acceptance/window')
    return order, station


def waiting(mission: Mission, plan: TravelPlan) -> bool:
    return mission.kind == 'reinforce' and not mission.return_plan and mission.step == plan.turn_index


def valid(db: Session, world: World, provider: City, order: ReinforcementOrder) -> bool:
    recipient = db.get(City, order.recipient_city_id)
    position = db.get(CityPosition, (world.id, order.recipient_city_id))
    if (recipient is None or recipient.account_id != order.recipient_account_id or position is None
            or (position.x, position.y) != (order.x, order.y)):
        return False
    permission = permitted(db, world, recipient, provider)
    return permission is not None and permission.id == order.permission_id


def close(db: Session, world: World, catalog: Catalog, mission: Mission, outcome: str) -> None:
    _, station = owned(db, world, catalog, mission)
    if station.closed_us is None:
        db.flush([mission])
        station.closed_us, station.outcome = mission.settled_us, outcome
        db.flush([station])


def return_home(db: Session, world: World, catalog: Catalog, mission: Mission,
                plan: TravelPlan, stock: Provisions, outcome: str) -> None:
    close(db, world, catalog, mission, outcome)
    returning = turn_home(db, world, catalog, mission, plan, mission.settled_us,
        outcome='recalled' if outcome == 'recalled' else 'reinforcement_'+outcome)
    mission.status = 'returning'
    # A blocked train may still occupy its own source tile. Its zero-leg
    # return is completed by the ordinary queue without inventing movement.
    mission.due_us = mission.settled_us + (returning.durations_us[0]*(2 if stock.slow else 1)
        if returning.durations_us else 0)


def on_step(db: Session, world: World, city: City, catalog: Catalog, mission: Mission,
            plan: TravelPlan, stock: Provisions) -> bool:
    order, station = owned(db, world, catalog, mission)
    if station.closed_us is not None:
        raise RuntimeError('Closed reinforcement cannot resume outbound travel')
    dismissed = db.get(ReinforcementDismissal, (world.id, mission.id))
    if dismissed is not None or not valid(db, world, city, order):
        return_home(db, world, catalog, mission, plan, stock, 'dismissed' if dismissed else 'blocked')
        return False
    if mission.step != plan.turn_index:
        return False
    if station.arrived_us is not None:
        raise RuntimeError('Reinforcement cannot arrive twice')
    db.flush([mission])
    station.arrived_us = mission.settled_us
    station.expires_us = mission.settled_us+order.station_seconds*1000000
    db.flush([station])
    if not order.station_seconds:
        return_home(db, world, catalog, mission, plan, stock, 'expired')
        return False
    mission.status = 'outbound'
    from app.logistics.reinforcement_supply import next_wake
    mission.due_us = next_wake(db, world, mission, station)
    return True


def settle_wait(db: Session, world: World, city: City, catalog: Catalog, mission: Mission,
                at: int, *, recalled: bool = False, announce: bool = True, defending: bool = False) -> None:
    plan = decode(mission)
    order, station = owned(db, world, catalog, mission)
    if (not waiting(mission, plan) or station.arrived_us is None or station.expires_us is None
            or station.closed_us is not None or not mission.settled_us <= at <= station.expires_us
            or (defending and (recalled or at >= mission.due_us))
            or (not recalled and not defending and at != mission.due_us)):
        raise RuntimeError('Reinforcement wait skipped its physical boundary')
    if load_state(db, world, city, catalog).time_us != at:
        raise RuntimeError('Reinforcement wait skipped its owned economy boundary')
    stock = stock_state(mission, plan)
    if at > mission.settled_us:
        mission.supplies = consume_carried(stock, mission.supplies, at-mission.settled_us)
    mission.settled_us = at
    population = city.population
    survivors = attrition(db, world, city, catalog, mission, stock)
    if population != city.population:
        replan_city(db, world, city, catalog)
    if survivors:
        outcome = ('recalled' if recalled else 'expired' if at == station.expires_us else
            'dismissed' if db.get(ReinforcementDismissal, (world.id, mission.id)) is not None else
            'blocked' if not valid(db, world, city, order) else None)
        if outcome:
            return_home(db, world, catalog, mission, plan, stock, outcome)
        else:
            # A battle boundary consumes elapsed stock but cannot postpone the
            # already scheduled hourly hunger/wait callback or frozen expiry.
            if not defending:
                from app.logistics.reinforcement_supply import next_wake
                mission.due_us = next_wake(db, world, mission, station)
    else:
        from app.exploration.mission_queue import destroy
        army = db.get(Army, mission.army_id)
        assert army is not None
        destroy(db, world, city, catalog, army, mission, stock)
    save_stock(mission, stock)
    if announce:
        clock = world_clock(db, world)
        clock.revision += 1
        notify(db, city, clock, 'reinforcement_station_updated', mission.id)
    db.flush()


def wake_pair(db: Session, world: World, catalog: Catalog, a: UUID, b: UUID, at: int) -> None:
    if catalog.reinforcement is None:
        return
    active = select(ReinforcementOrder.mission_id).join(ReinforcementStation,
        (ReinforcementStation.world_id == ReinforcementOrder.world_id) &
        (ReinforcementStation.mission_id == ReinforcementOrder.mission_id)).where(
        ReinforcementOrder.world_id == world.id, ReinforcementStation.arrived_us <= at,
        ReinforcementStation.closed_us.is_(None), or_(
            (ReinforcementOrder.city_id == a) & (ReinforcementOrder.recipient_city_id == b),
            (ReinforcementOrder.city_id == b) & (ReinforcementOrder.recipient_city_id == a)))
    db.execute(update(Mission).where(Mission.world_id == world.id, Mission.id.in_(active),
        Mission.status == 'outbound', Mission.return_plan == {}, Mission.due_us > at).values(due_us=at)
        .execution_options(synchronize_session='fetch'))


def require_defense_integration(db: Session, world: World, catalog: Catalog, city: City, at: int) -> None:
    if catalog.reinforcement is None:
        return
    present = db.scalar(select(ReinforcementStation.mission_id).join(ReinforcementOrder,
        (ReinforcementOrder.world_id == ReinforcementStation.world_id) &
        (ReinforcementOrder.mission_id == ReinforcementStation.mission_id)).where(
        ReinforcementOrder.world_id == world.id, ReinforcementOrder.recipient_city_id == city.id,
        ReinforcementStation.arrived_us <= at, ReinforcementStation.expires_us > at,
        ReinforcementStation.closed_us.is_(None)).limit(1))
    if present is not None:
        raise RuntimeError('Multi-owner reinforcement defense is not integrated')
