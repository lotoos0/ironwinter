"""World-ordered shared PvE and scouting events; no clock or transport ownership."""
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.content import Catalog
from app.exploration.missions import Mission
from app.npc.models import Camp
from app.npc.raids import Raid
from app.worlds.models import World


@dataclass(frozen=True)
class Event:
    due_us: int
    priority: int
    entity: Camp | Mission | Raid


def next_event(db: Session, world: World) -> Event | None:
    camp = db.scalar(select(Camp).where(Camp.world_id==world.id,Camp.next_us.is_not(None))
        .order_by(Camp.next_us,Camp.id).limit(1))
    mission = db.scalar(select(Mission).where(Mission.world_id==world.id,Mission.status!="completed")
        .order_by(Mission.due_us,Mission.id).limit(1))
    candidates = []
    raid = db.scalar(select(Raid).where(Raid.world_id==world.id,Raid.phase!="completed")
        .order_by(Raid.due_us,Raid.id).limit(1))
    if raid is not None:
        candidates.append(Event(raid.due_us,20,raid))
    if camp is not None:
        assert camp.next_us is not None
        candidates.append(Event(camp.next_us,0,camp))
    if mission is not None:
        candidates.append(Event(mission.due_us,10,mission))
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
        event = next_event(db,world)
        if event is None or event.due_us>target_us:
            return False
        if isinstance(event.entity,Camp):
            apply_camp_event(db,world,catalog,event.entity)
        else:
            mission=event.entity
            city=db.get(City,mission.city_id)
            if city is None or city.world_id!=world.id:
                raise RuntimeError("Invalid mission city in world queue")
            state,_=settle_economy_timeline(db,world,city,catalog,event.due_us,max_segments=max_segments)
            if state.time_us<event.due_us:
                return True
            if isinstance(mission,Mission):
                from app.outposts.transfers import settle_destination
                if settle_destination(db,world,catalog,mission,max_segments=max_segments):
                    return True
                from app.market.shipments import settle_destination as settle_trade_destination
                if settle_trade_destination(db, world, catalog, mission, max_segments=max_segments):
                    return True
                apply_step(db,world,city,catalog,mission)
            else:
                from app.npc.raid_service import apply_raid_event
                apply_raid_event(db,world,city,catalog,mission)
            from app.research.support import enabled
            if enabled(catalog):
                # Supply/collection/founding/upgrade can change support at this
                # exact boundary. Refresh research wake estimates without time
                # advancement or recursion into the shared event queue.
                settle_economy_timeline(db, world, city, catalog, event.due_us, max_segments=1)
    remaining=next_event(db,world)
    return remaining is not None and remaining.due_us<=target_us
