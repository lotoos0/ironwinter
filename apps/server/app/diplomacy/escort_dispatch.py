"""Provider commands use current convoy consent and the server's physical plan."""
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, StrictBool
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, world_clock
from app.content import Catalog
from app.diplomacy.escort_planning import approach, reserve
from app.exploration.mission_schemas import MissionQuote
from app.exploration.missions import Mission
from app.exploration.schemas import Position
from app.military.service import city_catalog, prepare
from app.npc.timeline import next_event
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view


class EscortCommand(Command):
    army_id: UUID
    convoy_mission_id: UUID
    expected_permission_id: UUID
    expected_revision: int = Field(strict=True, ge=0)
    confirm_risk: StrictBool


class EscortQuote(MissionQuote):
    convoy_mission_id: UUID
    permission_id: UUID
    world_revision: int


def available(db: Session, world: World, city: City, catalog: Catalog) -> None:
    if catalog.escort is None:
        raise HTTPException(409, 'escort_not_active')
    active = db.scalar(select(func.count()).select_from(Mission).where(
        Mission.world_id == world.id, Mission.city_id == city.id,
        Mission.kind == 'escort', Mission.status != 'completed')) or 0
    if active >= catalog.escort.maximum_active_orders:
        raise HTTPException(409, 'escort_order_capacity')


def quote(db: Session, world: World, actor: UUID, army_id: UUID, convoy_mission_id: UUID,
          expected_permission_id: UUID) -> EscortQuote:
    city, catalog = city_catalog(db, world, actor)
    available(db, world, city, catalog)
    clock = world_clock(db, world)
    now = game_time(clock, datetime.now(UTC))
    event = next_event(db, world, catalog)
    if event is not None and event.due_us <= now:
        raise HTTPException(409, 'catchup_pending')
    grant, plan = approach(db, world, city, army_id, convoy_mission_id, now)
    if grant != expected_permission_id:
        raise HTTPException(409, 'escort_permission_changed')
    x, y = plan.points[plan.turn_index]
    return EscortQuote(army_id=army_id, convoy_mission_id=convoy_mission_id, permission_id=grant,
        world_revision=clock.revision, target=Position(x=x, y=y), duration_us=plan.duration_us,
        outward_us=sum(plan.durations_us[:plan.turn_index]), cost=plan.costs, cargo_milli=plan.cargo_milli,
        vision=plan.vision, speed=plan.speed, modifiers=plan.modifiers)


def dispatch(db: Session, world: World, actor: UUID, key: UUID, body: EscortCommand) -> CommandResult:
    city, catalog, now = prepare(db, world, actor, body)
    available(db, world, city, catalog)
    if not body.confirm_risk:
        raise HTTPException(422, 'escort_confirmation_required')
    clock = world_clock(db, world)
    trip = reserve(db, world, city, body.army_id, body.convoy_mission_id, game_time(clock, now), key,
                   expected_permission_id=body.expected_permission_id)
    clock.revision += 1
    notify(db, city, clock, 'mission_dispatched', trip.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={'mission_id': str(trip.id)})
