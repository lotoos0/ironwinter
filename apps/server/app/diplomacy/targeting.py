"""Current authorized sight at an explicit, already-settled world boundary."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.content import Catalog
from app.exploration.geography import Point
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import current_vision
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.outposts.models import Outpost
from app.worlds.models import World


def visible_at(db: Session, world: World, city: City, catalog: Catalog, point: Point, at_us: int) -> bool:
    if city.world_id != world.id or catalog.exploration is None:
        raise ValueError('Sight requires the owned city and its exploration rules')
    def within(origin: Point, radius: int) -> bool:
        return radius > 0 and sum((a-b)**2 for a, b in zip(origin, point)) <= radius**2
    position = db.get(CityPosition, (world.id, city.id))
    if position and within((position.x, position.y), catalog.exploration.city_vision):
        return True
    if catalog.outposts is not None:
        for post in db.scalars(select(Outpost).where(Outpost.world_id == world.id,
                Outpost.account_id == city.account_id, Outpost.created_us <= at_us)):
            if within((post.x, post.y), catalog.outposts.definitions[post.kind].vision):
                return True
    for mission in db.scalars(select(Mission).where(Mission.world_id == world.id,
            Mission.account_id == city.account_id, Mission.status != 'completed',
            Mission.settled_us <= at_us, Mission.due_us >= at_us)):
        plan = decode(mission)
        if within(plan.points[mission.step], current_vision(db, world, catalog, mission)):
            return True
    return False
