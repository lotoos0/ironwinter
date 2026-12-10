"""Internal validated paid reinforcement launch; no player action activated yet."""
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, StrictBool
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, world_clock
from app.content import Catalog
from app.diplomacy.reinforcement_models import ReinforcementOrder, ReinforcementPermit, ReinforcementStation
from app.diplomacy.reinforcement_permissions import permitted
from app.exploration.mission_queue import decode
from app.exploration.mission_schemas import DispatchScout
from app.exploration.mission_service import launch, quoted_plan
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.travel import TravelPlan
from app.military.service import own_army, prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view


class ReinforcementCommand(Command):
    army_id: UUID
    recipient_city_id: UUID
    expected_permission_id: UUID
    station_seconds: int = Field(strict=True, ge=0, le=86400)
    confirm_risk: StrictBool


def plan(db: Session, world: World, city: City, catalog: Catalog, body: ReinforcementCommand,
         at: int) -> tuple[City, ReinforcementPermit, TravelPlan]:
    if catalog.reinforcement is None:
        raise HTTPException(409, 'reinforcement_not_active')
    recipient = db.get(City, body.recipient_city_id)
    if recipient is None or recipient.world_id != world.id or recipient.account_id == city.account_id:
        raise HTTPException(404, 'reinforcement_city_not_found')
    permission = permitted(db, world, recipient, city)
    if permission is None:
        raise HTTPException(409, 'reinforcement_permission_required')
    if permission.id != body.expected_permission_id:
        raise HTTPException(409, 'reinforcement_permission_changed')
    position = db.get(CityPosition, (world.id, recipient.id))
    if position is None:
        raise RuntimeError('Reinforcement recipient has no native city position')
    journey = quoted_plan(db, world, city, catalog,
        DispatchScout(army_id=body.army_id, x=position.x, y=position.y), at, station_seconds=body.station_seconds)
    return recipient, permission, journey


def dispatch(db: Session, world: World, actor: UUID, key: UUID, body: ReinforcementCommand) -> CommandResult:
    city, catalog, now = prepare(db, world, actor, body)
    if not body.confirm_risk:
        raise HTTPException(422, 'reinforcement_confirmation_required')
    clock = world_clock(db, world)
    at = game_time(clock, now)
    recipient, permission, journey = plan(db, world, city, catalog, body, at)
    assert catalog.reinforcement is not None
    active = db.scalar(select(func.count()).select_from(Mission).where(Mission.world_id == world.id,
        Mission.city_id == city.id, Mission.kind == 'reinforce', Mission.status != 'completed')) or 0
    if active >= catalog.reinforcement.maximum_active_orders:
        raise HTTPException(409, 'reinforcement_order_capacity')
    army = own_army(db, city, body.army_id)
    mission = launch(db, world, city, catalog, actor, army, key, journey, at, kind='reinforce')
    point = decode(mission).points[journey.turn_index]
    db.add(ReinforcementOrder(world_id=world.id, mission_id=mission.id, city_id=city.id,
        account_id=actor, army_id=army.id, catalog_id=world.catalog_id, issued_us=at,
        plan_hash=mission.plan_hash, permission_id=permission.id, recipient_city_id=recipient.id,
        recipient_account_id=recipient.account_id, x=point[0], y=point[1], station_seconds=body.station_seconds))
    db.flush()
    db.add(ReinforcementStation(world_id=world.id, mission_id=mission.id))
    db.flush()
    clock.revision += 1
    notify(db, city, clock, 'mission_dispatched', mission.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={'mission_id': str(mission.id)})
