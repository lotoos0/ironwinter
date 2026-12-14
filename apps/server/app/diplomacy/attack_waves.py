"""Opt-in alliance waves with independent native dispatch and arrival checks."""
from datetime import UTC, datetime
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import own_city, world_clock
from app.content import Catalog
from app.diplomacy.alliance_models import Alliance, AllianceMember, AttackWave
from app.diplomacy.attack_models import CityAttack
from app.diplomacy.attacks import AttackCommand, launch_attack, target
from app.exploration.mission_queue import dispatch_plan
from app.exploration.missions import Mission
from app.military.service import prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import CommandResult
from app.worlds.service import world_catalog


class WaveCommand(AttackCommand):
    alliance_id: UUID
    expected_alliance_revision: int = Field(strict=True, ge=1)
    operation_id: UUID | None


class WaveView(BaseModel):
    city_name: str
    scheduled_arrival_us: int
    is_lead: bool


class Coordination(BaseModel):
    alliance_id: UUID
    alliance_revision: int
    operation_id: UUID | None
    can_start: bool
    can_join: bool
    waves: list[WaveView]


def context(db: Session, world: World, city: City, catalog: Catalog) -> tuple[Alliance, bool]:
    if not catalog.alliance:
        raise HTTPException(409, 'alliances_not_active')
    membership = db.get(AllianceMember, (world.id, city.id))
    if not membership:
        raise HTTPException(404, 'alliance_not_found')
    alliance = db.get_one(Alliance, (world.id, membership.alliance_id))
    return alliance, membership.officer or alliance.leader_id == city.id


def current(db: Session, alliance: Alliance, target_id: UUID, at: int) -> AttackWave | None:
    w = AttackWave
    return db.scalar(select(w).join(CityAttack, (CityAttack.world_id == w.world_id)
        & (CityAttack.mission_id == w.mission_id)).join(Mission, (Mission.world_id == w.world_id)
        & (Mission.id == w.mission_id)).where(w.world_id == alliance.world_id, w.alliance_id == alliance.id,
        w.roster_revision == alliance.revision, w.target_id == target_id, w.is_lead, w.arrival_us > at,
        CityAttack.settled_us.is_(None), Mission.status == 'outbound', Mission.recall_requested_us.is_(None))
        .order_by(w.arrival_us, w.mission_id).limit(1))


def overview(db: Session, world: World, actor: UUID, target_id: UUID) -> Coordination:
    db.execute(select(World.id).where(World.id == world.id).with_for_update(read=True))
    city, catalog = own_city(db, world.id, actor), world_catalog(db, world)
    alliance, officer = context(db, world, city, catalog)
    at = game_time(world_clock(db, world), datetime.now(UTC))
    target(db, world, city, catalog, target_id, at)
    lead = current(db, alliance, target_id, at)
    waves: list[WaveView] = []
    joined = False
    if lead:
        w = AttackWave
        rows = db.execute(select(w, City.name, Mission.status, Mission.recall_requested_us)
            .join(City, (City.world_id == w.world_id) & (City.id == w.city_id))
            .join(Mission, (Mission.world_id == w.world_id) & (Mission.id == w.mission_id))
            .where(w.world_id == world.id, w.operation_id == lead.operation_id)
            .order_by(w.arrival_us, w.city_id))
        for wave, name, status, recall in rows:
            joined |= city.id == wave.city_id
            if status == 'outbound' and recall is None:
                waves.append(WaveView(city_name=name, scheduled_arrival_us=wave.arrival_us, is_lead=wave.is_lead))
    return Coordination(alliance_id=alliance.id, alliance_revision=alliance.revision,
        operation_id=lead.operation_id if lead else None, can_start=officer and not lead,
        can_join=lead is not None and not joined, waves=waves)


def dispatch(db: Session, world: World, actor: UUID, key: UUID, body: WaveCommand) -> CommandResult:
    city, catalog, now = prepare(db, world, actor, body)
    alliance, officer = context(db, world, city, catalog)
    if body.alliance_id != alliance.id or body.expected_alliance_revision != alliance.revision:
        raise HTTPException(409, 'alliance_conflict')
    at = game_time(world_clock(db, world), now)
    # Check sight before revealing whether this target has an open operation.
    target(db, world, city, catalog, body.target_city_id, at)
    lead = current(db, alliance, body.target_city_id, at)
    if body.operation_id is None:
        if not officer or lead:
            raise HTTPException(409, 'wave_conflict')
        operation = uuid5(world.id, f'attack-wave:{actor}:{key}')
    else:
        operation = body.operation_id
        if not lead or lead.operation_id != operation or db.scalar(select(AttackWave.mission_id).where(
                AttackWave.world_id == world.id, AttackWave.operation_id == operation, AttackWave.city_id == city.id)):
            raise HTTPException(409, 'wave_conflict')
    result = launch_attack(db, world, city, catalog, now, key, body)
    mission = db.get_one(Mission, UUID(result.result['mission_id']))
    plan = dispatch_plan(mission)
    arrival = at + sum(plan.durations_us[:plan.turn_index])
    db.add(AttackWave(world_id=world.id, mission_id=mission.id, operation_id=operation, alliance_id=alliance.id,
        roster_revision=alliance.revision, city_id=city.id, target_id=body.target_city_id,
        is_lead=lead is None, arrival_us=arrival))
    db.flush()
    result.result.update(operation_id=str(operation), scheduled_arrival_us=arrival)
    return result
