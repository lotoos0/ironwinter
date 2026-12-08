"""Private-route-safe native deployed-army discovery for interception services.

Internal application service only: no player endpoint/action is activated here.
The world lock keeps current fog and target positions in the same event state.
Contacts describe visible formations, not a promise of hostile legality or cargo.
"""
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import case, select, tuple_
from sqlalchemy.orm import Session

from app.cities.models import City
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.schemas import Position
from app.exploration.service import map_view
from app.worlds.service import member, visible_world, world_catalog


class FormationContact(BaseModel):
    mission_id: UUID
    city_id: UUID
    city_name: str
    position: Position
    observed_us: int


class FormationSight(BaseModel):
    observed_us: int
    catching_up: bool
    contacts: list[FormationContact]


def read(db: Session, world_id: UUID, actor: UUID, *, x: int | None = None, y: int | None = None,
         width: int = 16, height: int = 16, offset: int = 0, limit: int = 25) -> FormationSight:
    if (any(type(v) is not int for v in (width, height, offset, limit))
            or not 1 <= width <= 32 or not 1 <= height <= 32 or not 0 <= offset <= 100000 or not 1 <= limit <= 50
            or any(v is not None and (type(v) is not int or not 0 <= v < 256) for v in (x, y))):
        raise ValueError('Invalid formation sight page')
    world = visible_world(db, world_id, actor, lock=True)
    member(db, world.id, actor)
    catalog = world_catalog(db, world)
    if catalog.exploration is None:
        raise HTTPException(409, 'exploration_not_active')
    view = map_view(db, world, actor, catalog.exploration, x, y, width, height, frontier=catalog.npc is not None)
    result = FormationSight(observed_us=view.game_us, catching_up=view.catching_up, contacts=[])
    if view.catching_up:
        return result
    visible = sorted((tile.x, tile.y) for tile in view.tiles if tile.visibility == 'visible')
    if not visible:
        return result
    # All geometry and owner/world/time filtering precede offset/limit. Hidden
    # or own formations cannot crowd a page or leak through scan cursors.
    active_plan = case((Mission.return_plan != {}, Mission.return_plan), else_=Mission.plan)
    position = active_plan['points'][Mission.step]
    px, py = position[0].as_integer(), position[1].as_integer()
    rows = db.execute(select(Mission, City.name, px, py).join(City,
        (City.world_id == Mission.world_id) & (City.id == Mission.city_id) & (City.account_id == Mission.account_id)).where(
            Mission.world_id == world.id, Mission.catalog_id == world.catalog_id, Mission.account_id != actor,
            Mission.status != 'completed', Mission.settled_us <= view.game_us, Mission.due_us > view.game_us,
            tuple_(px, py).in_(visible)).order_by(Mission.started_us, Mission.id).offset(offset).limit(limit))
    for mission, city_name, point_x, point_y in rows:
        plan = decode(mission)
        if plan.points[mission.step] != (point_x, point_y):
            raise RuntimeError('Formation sight does not match the owned mission plan')
        result.contacts.append(FormationContact(mission_id=mission.id, city_id=mission.city_id,
            city_name=city_name, position=Position(x=point_x, y=point_y), observed_us=view.game_us))
    return result
