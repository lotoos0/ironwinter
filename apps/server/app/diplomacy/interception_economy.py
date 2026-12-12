"""Bounded pre-movement counterpart settlement for actual interception events."""
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.content import Catalog
from app.diplomacy.interception_models import InterceptionOrder
from app.diplomacy.patrol_models import InterceptionPatrol
from app.economy.kernel import settle_economy_timeline
from app.economy.models import EconomyCheckpoint
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.logistics.disruption import arrives
from app.worlds.models import World


def settle_counterparts(db: Session, world: World, catalog: Catalog, mission: Mission,
                        *, max_segments: int = 128, city_limit: int = 64) -> bool:
    """Return pending before changing the current mission's physical boundary.

    Each invocation shares one segment budget across counterpart cities. Already
    drained checkpoints disappear from the next bounded query, so retries make
    progress without scanning all world members or repeatedly charging stock.
    Caller holds the world lock and owns commit/rollback, as for all events.
    """
    if (type(max_segments) is not int or max_segments < 1 or type(city_limit) is not int
            or not 1 <= city_limit <= 64):
        raise ValueError('Invalid interception settlement budget')
    if mission.world_id != world.id or mission.catalog_id != world.catalog_id:
        raise RuntimeError('Cross-world interception economy boundary')
    if catalog.interception is None:
        return False
    plan = decode(mission)
    at = mission.due_us
    holding = mission.kind == 'intercept' and not mission.return_plan and mission.step == plan.turn_index
    moving = (not holding and mission.step < len(plan.points)-1
        and arrives(db, world, catalog, mission, plan))
    # A target's next actual tile may be occupied by waiting hostile patrols.
    # Never use the target's later itinerary or a patrol's planned future tile.
    point = plan.points[mission.step+1] if moving and mission.step+1 < len(plan.points)-1 else None
    matching = select(InterceptionOrder.city_id).join(InterceptionPatrol,
        (InterceptionPatrol.world_id == InterceptionOrder.world_id) &
        (InterceptionPatrol.mission_id == InterceptionOrder.mission_id)).join(Mission,
        (Mission.world_id == InterceptionOrder.world_id) &
        (Mission.id == InterceptionOrder.mission_id)).where(
        InterceptionOrder.world_id == world.id, InterceptionOrder.target_mission_id == mission.id,
        InterceptionOrder.x == (point[0] if point is not None else -1),
        InterceptionOrder.y == (point[1] if point is not None else -1),
        InterceptionPatrol.closed_us.is_(None), InterceptionPatrol.arrived_us <= at,
        InterceptionPatrol.expires_us > at, Mission.status == 'outbound')
    target_city: UUID | None = None
    if mission.kind == 'intercept' and not mission.return_plan and mission.recall_requested_us is None:
        from app.diplomacy.patrols import owned
        order, patrol = owned(db, world, catalog, mission)
        probing = ((moving and mission.step+1 == plan.turn_index) or
            (holding and patrol.expires_us is not None and at < patrol.expires_us))
        if probing and patrol.closed_us is None:
            target = db.get(Mission, order.target_mission_id)
            if (target is not None and target.status != 'completed' and target.settled_us <= at < target.due_us
                    and decode(target).points[target.step] == (order.x, order.y)):
                target_city = order.target_city_id
    if point is None and target_city is None:
        return False
    participants = or_(City.id.in_(matching), City.id == target_city)
    if catalog.escort is not None:
        from app.diplomacy.escort_defense import provider_cities
        from app.diplomacy.escort_permissions import CONVOYS
        if target_city is not None:
            participants = or_(participants, City.id.in_(provider_cities(
                world, order.target_mission_id, (order.x, order.y), at)))
        if point is not None and mission.kind in CONVOYS:
            # A moving carrier can meet a waiting patrol. Do not advance
            # unrelated provider economies merely because a train moved.
            participants = or_(participants, matching.exists() &
                               City.id.in_(provider_cities(world, mission.id, point, at)))
    query = select(City).join(EconomyCheckpoint,
        (EconomyCheckpoint.world_id == City.world_id) & (EconomyCheckpoint.city_id == City.id)).where(
        City.world_id == world.id, City.id != mission.city_id, EconomyCheckpoint.catalog_id == world.catalog_id,
        EconomyCheckpoint.settled_us != at, participants
        ).order_by(City.id)
    remaining = max_segments
    for city in db.scalars(query.limit(city_limit)):
        checkpoint = db.get(EconomyCheckpoint, (world.id, city.id))
        assert checkpoint is not None
        if checkpoint.settled_us > at:
            raise RuntimeError('Interception counterpart crossed its economy boundary')
        if remaining < 1:
            return True
        economy, trace = settle_economy_timeline(db, world, city, catalog, at, max_segments=remaining)
        remaining -= max(1, trace.economy.segments)
        if economy.time_us < at:
            return True
    # Includes rows beyond the city cap; flushed checkpoints make this a real
    # continuation test rather than a count inferred from the previous page.
    return db.scalar(query.limit(1)) is not None
