"""Physical train interruption; repairs resume a real leg, never teleport arrival."""
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.content import Catalog
from app.exploration.missions import Mission
from app.exploration.travel import TravelPlan
from app.logistics.models import RailTrack
from app.worlds.models import World


def waiting_since(mission: Mission) -> int | None:
    value = mission.operation.get('rail_wait_since_us')
    if value is not None and (type(value) is not int or value < mission.started_us):
        raise RuntimeError('Invalid persisted train wait timestamp')
    return value


def usable(db: Session, world: World, catalog: Catalog, mission: Mission, plan: TravelPlan) -> bool:
    if plan.algorithm != 'rail-travel-1':
        return True
    if catalog.rail is None:
        raise RuntimeError('Train has no immutable infrastructure rules')
    if mission.step >= len(plan.points) - 1:
        return True
    a, b = sorted((plan.points[mission.step], plan.points[mission.step + 1]))
    leased = [UUID(t['id']) for t in mission.operation['rail_authorization']['tracks']]
    return db.scalar(select(RailTrack.id).where(RailTrack.world_id == world.id,
        RailTrack.catalog_id == world.catalog_id, RailTrack.id.in_(leased),
        RailTrack.a_x == a[0], RailTrack.a_y == a[1], RailTrack.b_x == b[0], RailTrack.b_y == b[1],
        RailTrack.commissioned_us.is_not(None), RailTrack.condition >= catalog.rail.minimum_condition)) is not None


def arrives(db: Session, world: World, catalog: Catalog, mission: Mission, plan: TravelPlan) -> bool:
    return (plan.algorithm != 'rail-travel-1' or
            (waiting_since(mission) is None and usable(db, world, catalog, mission, plan)))


def clear(mission: Mission) -> None:
    mission.operation = {k: v for k, v in mission.operation.items() if k != 'rail_wait_since_us'}
