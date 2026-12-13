"""World-ordered shared PvE and scouting events; no clock or transport ownership."""
from dataclasses import dataclass

from sqlalchemy import ColumnElement, case, literal, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.content import Catalog
from app.exploration.missions import Mission
from app.npc.models import Camp
from app.npc.raids import Raid
from app.worlds.models import World
from app.simulation.models import Job, ScheduledEvent


@dataclass(frozen=True)
class Event:
    due_us: int
    priority: int
    entity: Camp | Mission | Raid | ScheduledEvent
    unload: bool = False


def next_event(db: Session, world: World, catalog: Catalog | None = None) -> Event | None:
    if catalog is None:
        from app.worlds.service import world_catalog
        catalog = world_catalog(db, world)
    camp = db.scalar(select(Camp).where(Camp.world_id==world.id,Camp.next_us.is_not(None))
        .order_by(Camp.next_us,Camp.id).limit(1))
    mission_query = select(Mission).where(Mission.world_id==world.id,Mission.status!="completed")
    if catalog.interception is not None or catalog.reinforcement is not None:
        # A stationary wake does not vacate its tile. Refresh that occupancy
        # before other movements/encounters, then perform courier handover.
        holding = Mission.kind.in_(['intercept', 'reinforce']) & (Mission.return_plan == {}) & (
            Mission.step == Mission.plan['turn_index'].as_integer())
        # Settle the carrier, then its escorts, before an arriving patrol
        # checks occupancy. Escort worlds schedule handovers separately.
        escort_priority = case((Mission.kind == 'escort', 4), else_=0)
        courier_priority = 3
        holding_priority: ColumnElement[int] = literal(-2)
        if catalog.escort is not None:
            from sqlalchemy.orm import aliased
            from app.diplomacy.escort_models import EscortOrder
            from app.diplomacy.interception_models import InterceptionOrder
            # A patrol woken by a convoy must observe actual escort arrivals,
            # including after a worker checkpoint between the two movements.
            guard = aliased(Mission)
            pending = select(InterceptionOrder.mission_id).join(EscortOrder,
                EscortOrder.convoy_mission_id == InterceptionOrder.target_mission_id
            ).join(guard, guard.id == EscortOrder.mission_id).where(
                InterceptionOrder.world_id == world.id, InterceptionOrder.mission_id == Mission.id,
                EscortOrder.world_id == world.id, guard.world_id == world.id,
                guard.status == 'outbound', guard.due_us == Mission.due_us).exists()
            holding_priority = case((pending, 5), else_=-2)
            courier_priority = 0
            escort_priority = case((Mission.kind == 'escort', 1), else_=0)
        mission_query = mission_query.order_by(Mission.due_us, case(
            (holding, holding_priority), (Mission.kind == 'reinforce', -1),
            (Mission.kind == 'field_supply', courier_priority), (Mission.kind == 'intercept', 2),
            else_=escort_priority), Mission.id)
    elif catalog.field_supply is not None:
        # Actual recipient arrivals/combat/recalls precede same-time handovers.
        mission_query = mission_query.order_by(Mission.due_us, case((Mission.kind == 'field_supply', 1), else_=0), Mission.id)
    else:
        mission_query = mission_query.order_by(Mission.due_us, Mission.id)
    mission = db.scalar(mission_query.limit(1))
    candidates = []
    if catalog.rail is not None:
        work = db.scalar(select(ScheduledEvent).join(Job, Job.id == ScheduledEvent.job_id).where(
            ScheduledEvent.world_id == world.id, ScheduledEvent.done.is_(False),
            Job.world_id == world.id, Job.status == 'active').order_by(ScheduledEvent.due_us, ScheduledEvent.id).limit(1))
        if work is not None:
            candidates.append(Event(work.due_us, 5, work))
    raid = db.scalar(select(Raid).where(Raid.world_id==world.id,Raid.phase!="completed")
        .order_by(Raid.due_us,Raid.id).limit(1))
    if raid is not None:
        candidates.append(Event(raid.due_us,20,raid))
    if camp is not None:
        assert camp.next_us is not None
        candidates.append(Event(camp.next_us,0,camp))
    if mission is not None:
        priority = (12 if mission.kind == 'field_supply' else 11 if mission.kind == 'intercept' else 10
            ) if catalog.interception is not None else (11 if mission.kind == 'field_supply' else 10)
        if (mission.kind in {'intercept', 'reinforce'} and not mission.return_plan
                and mission.step == mission.plan.get('turn_index')):
            priority = 9
        candidates.append(Event(mission.due_us, priority, mission))
    if catalog.escort is not None:
        # A transit order at the turnaround is a durable pending unload, even
        # across worker checkpoints. Defeat already settles it as undelivered.
        from app.market.models import MarketOrder
        from app.logistics.supply_models import SupplyDelivery
        from app.exploration.mission_queue import OUTPOST_OPERATIONS
        trade = select(MarketOrder.id).where(MarketOrder.world_id == world.id,
            MarketOrder.mission_id == Mission.id, MarketOrder.phase == 'transit').exists()
        supply = select(SupplyDelivery.mission_id).where(SupplyDelivery.world_id == world.id,
            SupplyDelivery.mission_id == Mission.id, SupplyDelivery.outcome == 'pending').exists()
        delivery = db.scalar(select(Mission).where(
            Mission.world_id == world.id, Mission.status == 'returning',
            Mission.return_plan == {}, Mission.step == Mission.plan['turn_index'].as_integer(),
            ((Mission.kind == 'market_delivery') & trade) | ((Mission.kind == 'field_supply') & supply)
            | (Mission.kind.in_(OUTPOST_OPERATIONS) & (Mission.outcome == ''))
        ).order_by(Mission.settled_us, Mission.id).limit(1))
        if delivery is not None:
            candidates.append(Event(delivery.settled_us, 13, delivery, unload=True))
    return min(candidates,key=lambda e:(e.due_us,e.priority,e.entity.id)) if candidates else None


def settle_events(db: Session, world: World, catalog: Catalog, target_us: int,
                  *, event_limit: int = 128, max_segments: int = 128) -> bool:
    """Return pending without skipping a boundary; all partial work is committable."""
    from app.economy.kernel import settle_economy_timeline
    from app.exploration.mission_queue import apply_step
    from app.npc.service import apply_camp_event
    if catalog.npc is None or event_limit<1 or max_segments<1:
        raise ValueError("Invalid world event budget/rules")
    for _ in range(event_limit):
        event = next_event(db,world,catalog)
        if event is None or event.due_us>target_us:
            return False
        if isinstance(event.entity,Camp):
            apply_camp_event(db,world,catalog,event.entity)
        else:
            mission=event.entity
            if isinstance(mission, ScheduledEvent):
                job = db.get(Job, mission.job_id)
                if job is None or job.world_id != world.id:
                    raise RuntimeError('World work wake has no matching job')
                city_id = job.city_id
            else:
                city_id = mission.city_id
            city=db.get(City,city_id)
            if city is None or city.world_id!=world.id:
                raise RuntimeError("Invalid mission city in world queue")
            state,_=settle_economy_timeline(db,world,city,catalog,event.due_us,max_segments=max_segments)
            if state.time_us<event.due_us:
                return True
            if isinstance(mission, ScheduledEvent):
                # The city work loop has completed or rescheduled this wake.
                # Shared infrastructure is now correct before later train steps.
                pass
            elif isinstance(mission, Mission) and event.unload:
                if mission.kind == 'field_supply':
                    from app.logistics.supply_arrival import arrive as handover
                    handover(db, world, catalog, mission)
                elif mission.kind == 'market_delivery':
                    from app.market.shipments import arrive
                    arrive(db, world, city, catalog, mission)
                else:
                    from app.exploration.mission_queue import decode, outpost_arrival
                    from app.exploration.mission_stock import save_stock, stock_state
                    stock = stock_state(mission, decode(mission))
                    outpost_arrival(db, world, city, catalog, mission, stock)
                    save_stock(mission, stock)
                db.flush()
            elif isinstance(mission,Mission):
                from app.diplomacy.interception_economy import settle_counterparts
                if settle_counterparts(db, world, catalog, mission, max_segments=max_segments):
                    return True
                from app.exploration.mission_queue import decode
                from app.logistics.disruption import arrives
                if arrives(db, world, catalog, mission, decode(mission)):
                    from app.outposts.transfers import settle_destination
                    if settle_destination(db,world,catalog,mission,max_segments=max_segments):
                        return True
                    from app.market.shipments import settle_destination as settle_trade_destination
                    if settle_trade_destination(db, world, catalog, mission, max_segments=max_segments):
                        return True
                    from app.diplomacy.attack_arrival import settle_destination as settle_attack_destination
                    if settle_attack_destination(db, world, catalog, mission, max_segments=max_segments):
                        return True
                apply_step(db,world,city,catalog,mission)
            else:
                if mission.phase == 'outbound':
                    from app.diplomacy.reinforcement_economy import settle_providers
                    if settle_providers(db, world, catalog, city, event.due_us, max_segments=max_segments):
                        return True
                from app.npc.raid_service import apply_raid_event
                apply_raid_event(db,world,city,catalog,mission)
            from app.research.support import enabled
            if enabled(catalog):
                # Supply/collection/founding/upgrade can change support at this
                # exact boundary. Refresh research wake estimates without time
                # advancement or recursion into the shared event queue.
                settle_economy_timeline(db, world, city, catalog, event.due_us, max_segments=1)
    remaining=next_event(db,world,catalog)
    return remaining is not None and remaining.due_us<=target_us
