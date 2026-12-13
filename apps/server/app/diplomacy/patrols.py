"""World-ordered physical interception patrols; never a scout/battle fallback."""
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, world_clock
from app.content import Catalog
from app.diplomacy.interception import Transit, arrive as authorize_arrival
from app.diplomacy.interception_models import InterceptionOrder
from app.diplomacy.patrol_models import InterceptionPatrol
from app.diplomacy.protection import party
from app.diplomacy.relations import latest, state
from app.diplomacy.targeting import visible_at
from app.economy.kernel import replan_city
from app.economy.persistence import load_state
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import attrition, save_stock, stock_state
from app.exploration.missions import Mission
from app.exploration.provisions import Provisions, consume_carried
from app.exploration.recall import turn_home
from app.exploration.travel import TravelPlan
from app.military.models import Army, UnitStack
from app.worlds.models import World


def owned(db: Session, world: World, catalog: Catalog, mission: Mission) -> tuple[InterceptionOrder, InterceptionPatrol]:
    order = db.get(InterceptionOrder, (world.id, mission.id))
    patrol = db.get(InterceptionPatrol, (world.id, mission.id))
    if (catalog.interception is None or order is None or patrol is None
            or (mission.world_id, mission.catalog_id, mission.kind, mission.city_id, mission.account_id,
                mission.army_id, mission.plan_hash, mission.started_us) !=
            (world.id, world.catalog_id, 'intercept', order.city_id, order.account_id,
                order.army_id, order.plan_hash, order.issued_us)):
        raise RuntimeError('Interception owned patrol settlement is not integrated')
    return order, patrol


def close(db: Session, world: World, catalog: Catalog, mission: Mission, outcome: str) -> None:
    if mission.kind != 'intercept':
        return
    _, patrol = owned(db, world, catalog, mission)
    if patrol.closed_us is None:
        # Native arrival/closure checks read the physical mission boundary.
        db.flush([mission])
        patrol.closed_us, patrol.outcome = mission.settled_us, outcome
        db.flush([patrol])


def waiting(mission: Mission, plan: TravelPlan) -> bool:
    return mission.kind == 'intercept' and not mission.return_plan and mission.step == plan.turn_index


def probe(db: Session, world: World, city: City, catalog: Catalog, mission: Mission, at: int,
          stock: Provisions, *, target_stock: Provisions | None = None) -> str | None:
    """Resolve an actual legal encounter or return blocked/no contact.

    Invisible/moved/completed targets do not shorten the paid window and disclose
    hidden progress through the interceptor's return timing.
    """
    order, patrol = owned(db, world, catalog, mission)
    target = db.get(Mission, order.target_mission_id)
    if (patrol.closed_us is not None or target is None or target.status == 'completed'
            or not target.settled_us <= at < target.due_us
            or decode(target).points[target.step] != (order.x, order.y)):
        return None
    if not visible_at(db, world, city, catalog, (order.x, order.y), at):
        return None
    other, army = db.get(City, order.target_city_id), db.get(Army, order.target_army_id)
    if (other is None or army is None or army.status != 'deployed'
            or db.scalar(select(UnitStack.unit).where(UnitStack.world_id == world.id,
                UnitStack.army_id == army.id, UnitStack.count > 0).limit(1)) is None):
        return None
    pair = state(city.id, other.id, latest(db, world, city.id, other.id))
    decision = authorize_arrival(party(db, world, city, catalog), mission.army_id, order.anchor(),
        Transit(party(db, world, other, catalog), target.id, target.army_id, (order.x, order.y),
            target.settled_us, target.due_us, target.status), (order.x, order.y), pair.relation, at, visible=True)
    if decision.miss is not None:
        return None
    if not decision.allowed:
        return 'blocked'
    from app.diplomacy.field_encounter import resolve
    return 'battle' if resolve(db, world, city, catalog, mission, target, stock, target_stock=target_stock) else None


def return_home(db: Session, world: World, catalog: Catalog, mission: Mission,
                plan: TravelPlan, stock: Provisions, outcome: str) -> TravelPlan:
    close(db, world, catalog, mission, outcome)
    returning = turn_home(db, world, catalog, mission, plan, mission.settled_us,
        outcome='recalled' if outcome == 'recalled' else 'interception_'+outcome)
    mission.status = 'returning'
    mission.due_us = mission.settled_us + returning.durations_us[0]*(2 if stock.slow else 1)
    return returning


def arrive(db: Session, world: World, city: City, catalog: Catalog, mission: Mission,
           plan: TravelPlan, stock: Provisions) -> bool:
    order, patrol = owned(db, world, catalog, mission)
    if patrol.arrived_us is not None or patrol.closed_us is not None:
        raise RuntimeError('Interception patrol already arrived')
    db.flush([mission])
    patrol.arrived_us = mission.settled_us
    patrol.expires_us = mission.settled_us + order.patrol_seconds*1000000
    db.flush([patrol])
    contact = probe(db, world, city, catalog, mission, mission.settled_us, stock)
    if contact == 'battle':
        return False
    if contact == 'blocked':
        return_home(db, world, catalog, mission, plan, stock, 'blocked')
        return False
    if order.patrol_seconds == 0:
        return_home(db, world, catalog, mission, plan, stock, 'missed')
        return False
    from app.logistics.patrol_supply import next_wake
    mission.due_us = next_wake(db, world, mission, patrol)
    mission.status = 'outbound'
    return True


def settle_wait(db: Session, world: World, city: City, catalog: Catalog, mission: Mission,
                at: int, *, recalled: bool = False, announce: bool = True,
                target_stock: Provisions | None = None) -> None:
    plan = decode(mission)
    _, patrol = owned(db, world, catalog, mission)
    if (not waiting(mission, plan) or patrol.arrived_us is None or patrol.expires_us is None
            or patrol.closed_us is not None or not mission.settled_us <= at <= patrol.expires_us
            or (not recalled and at != mission.due_us)):
        raise RuntimeError('Interception wait skipped its physical boundary')
    if load_state(db, world, city, catalog).time_us != at:
        raise RuntimeError('Interception wait skipped its economy boundary')
    stock = stock_state(mission, plan)
    mission.supplies = consume_carried(stock, mission.supplies, at-mission.settled_us)
    mission.settled_us = at
    population = city.population
    survivors = attrition(db, world, city, catalog, mission, stock)
    if population != city.population:
        replan_city(db, world, city, catalog)
    if survivors:
        contact = None if recalled or at == patrol.expires_us else probe(
            db, world, city, catalog, mission, at, stock, target_stock=target_stock)
        if contact == 'battle':
            return
        outcome = ('recalled' if recalled else 'missed' if at == patrol.expires_us else
            'blocked' if contact == 'blocked' else None)
        if outcome is None:
            from app.logistics.patrol_supply import next_wake
            mission.due_us = next_wake(db, world, mission, patrol)
            kind = 'interception_patrol_observed'
        else:
            return_home(db, world, catalog, mission, plan, stock, outcome)
            kind = 'mission_recall_requested' if recalled else 'interception_patrol_ended'
    else:
        from app.exploration.mission_queue import destroy
        army = db.get(Army, mission.army_id)
        assert army is not None
        destroy(db, world, city, catalog, army, mission, stock)
        kind = 'mission_completed'
    save_stock(mission, stock)
    if announce:
        clock = world_clock(db, world)
        clock.revision += 1
        notify(db, city, clock, kind, mission.id)
    db.flush()


def recall_waiting(db: Session, world: World, city: City, catalog: Catalog, mission: Mission, at: int) -> None:
    if waiting(mission, decode(mission)):
        settle_wait(db, world, city, catalog, mission, at, recalled=True, announce=False)


def moving_target(db: Session, world: World, catalog: Catalog, target: Mission, at: int, stock: Provisions) -> None:
    if catalog.interception is None or target.due_us <= at:
        return
    plan = decode(target)
    point = plan.points[target.step]
    # Wake native mission events instead of resolving all counterparties in a
    # target's movement call. The existing per-world event/segment budgets then
    # govern each interceptor's economy, provisions and encounter independently.
    matching = select(InterceptionOrder.mission_id).join(InterceptionPatrol,
        (InterceptionPatrol.world_id == InterceptionOrder.world_id) &
        (InterceptionPatrol.mission_id == InterceptionOrder.mission_id)).where(
        InterceptionOrder.world_id == world.id,
        InterceptionOrder.target_mission_id == target.id, InterceptionOrder.x == point[0],
        InterceptionOrder.y == point[1], InterceptionPatrol.closed_us.is_(None),
        InterceptionPatrol.arrived_us <= at, InterceptionPatrol.expires_us > at)
    # One encounter at this movement boundary. Further occupants become normal
    # budgeted same-time interceptor events; never loop over unbounded battles.
    occupant = db.execute(select(Mission, City).join(City, City.id == Mission.city_id).where(
        Mission.world_id == world.id, Mission.status == 'outbound', Mission.id.in_(matching))
        .order_by(Mission.id).limit(1)).first()
    # Trade and supply unloading have post-encounter events in escort worlds.
    if (occupant is not None and catalog.escort is not None
            and (target.step != plan.turn_index or target.kind in {'market_delivery', 'field_supply'})):
        from app.diplomacy.escort_models import EscortOrder
        pending = db.scalar(select(EscortOrder.mission_id).join(
            Mission, Mission.id == EscortOrder.mission_id).where(
            EscortOrder.world_id == world.id, EscortOrder.convoy_mission_id == target.id,
            Mission.world_id == world.id, Mission.status == 'outbound', Mission.due_us == at).limit(1))
        if pending is not None:
            occupant = None
    if occupant is not None:
        mission, city = occupant
        mission.due_us = at
        settle_wait(db, world, city, catalog, mission, at, target_stock=stock)
    db.execute(update(Mission).where(Mission.world_id == world.id, Mission.status == 'outbound',
        Mission.id.in_(matching), Mission.due_us > at).values(due_us=at)
        .execution_options(synchronize_session='fetch'))
