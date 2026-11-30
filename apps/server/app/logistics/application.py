"""Authenticated callers share the paid rail work rules and private projections."""
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.service import notify, own_city, world_clock
from app.exploration.geography import Point
from app.exploration.models import CityPosition, Observation
from app.exploration.schemas import Contact
from app.logistics.rules import RailRules
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import project_timeline
from app.logistics import permissions, work
from app.logistics.models import RailTrack, RailWorkEdge
from app.military.service import prepare
from app.simulation.clock import game_time
from app.simulation.models import Job
from app.worlds.models import World
from app.worlds.schemas import ClockView, Command, CommandResult
from app.worlds.service import clock_view, member, world_catalog


class RailPoint(BaseModel):
    model_config = ConfigDict(extra='forbid')
    x: int = Field(strict=True, ge=0, le=255)
    y: int = Field(strict=True, ge=0, le=255)


class RailOverview(BaseModel):
    rules: RailRules
    clock: ClockView
    home: RailPoint
    catching_up: bool


def contacts(db: Session, world: World, account_id: UUID, offset: int, limit: int) -> list[Contact]:
    member(db, world.id, account_id)
    city = own_city(db, world.id, account_id)
    if world_catalog(db, world).rail is None:
        raise HTTPException(409, 'rail_not_active')
    # Read remembered intelligence, never turn explored territory into live intel.
    rows = db.scalars(select(Observation).where(Observation.world_id == world.id,
        Observation.account_id == account_id, Observation.payload['city']['city_id'].as_string().is_not(None),
        Observation.payload['city']['city_id'].as_string() != str(city.id))
        .order_by(Observation.observed_us.desc(), Observation.x, Observation.y).offset(offset).limit(limit))
    return [Contact.model_validate(row.payload['city']) for row in rows]


def overview(db: Session, world: World, account_id: UUID) -> RailOverview:
    member(db, world.id, account_id)
    city, catalog = own_city(db, world.id, account_id), world_catalog(db, world)
    if catalog.rail is None:
        raise HTTPException(409, 'rail_not_active')
    now = datetime.now(UTC)
    clock = world_clock(db, world)
    at_us = game_time(clock, now)
    state, _, trace = project_timeline(db, world, city, catalog, at_us)
    home = db.get(CityPosition, (world.id, city.id))
    if home is None:
        raise RuntimeError('Rail city has no position')
    return RailOverview(rules=catalog.rail, clock=clock_view(clock, now), home=RailPoint(x=home.x, y=home.y),
        catching_up=trace.pending_events or state.time_us != at_us)


class BuildRail(Command):
    plot: int = Field(strict=True, ge=0, le=11)
    points: list[RailPoint] = Field(min_length=2, max_length=65)


class RepairRail(Command):
    plot: int = Field(strict=True, ge=0, le=11)
    track_ids: list[UUID] = Field(min_length=1, max_length=64)


class RailQuote(BaseModel):
    cost: dict[str, int]
    base_work_us: int
    affordable: bool
    quoted_us: int
    revision: int
    edge_count: int


def quote(db: Session, world: World, account_id: UUID, body: BuildRail | RepairRail) -> RailQuote:
    member(db, world.id, account_id)
    city, catalog = own_city(db, world.id, account_id), world_catalog(db, world)
    if catalog.rail is None:
        raise HTTPException(409, 'rail_not_active')
    clock = world_clock(db, world)
    at_us = game_time(clock, datetime.now(UTC))
    state, _, trace = project_timeline(db, world, city, catalog, at_us)
    if trace.pending_events or state.time_us != at_us:
        raise HTTPException(409, 'catchup_pending')
    work.station(db, world, city, catalog, body.plot, at_us, projected=state)
    if isinstance(body, BuildRail):
        points: tuple[Point, ...] = tuple((p.x, p.y) for p in body.points)
        try:
            count = len(work.build_edges(db, world, city, catalog, points))
        except ValueError as error:
            raise HTTPException(422, 'rail_path_invalid') from error
        cost, seconds = work.build_cost(catalog, count)
    else:
        tracks = work.repair_tracks(db, world, city, catalog, tuple(body.track_ids))
        count = len(tracks)
        cost, seconds = work.repair_cost(catalog, tracks)
    return RailQuote(cost=cost, base_work_us=seconds * 1000000, edge_count=count,
        affordable=all(state.stocks[r] // Q >= v for r, v in cost.items()), quoted_us=at_us,
        revision=clock.revision)


class TrackView(BaseModel):
    id: UUID
    owner_city_id: UUID
    owned: bool
    a: RailPoint
    b: RailPoint
    condition: int
    commissioned_us: int | None
    job_id: UUID | None


class WorkEdgeView(BaseModel):
    track_id: UUID | None
    a: RailPoint | None
    b: RailPoint | None
    condition_before: int | None


class RailJobView(BaseModel):
    id: UUID
    kind: str
    status: str
    started_us: int
    due_us: int
    cost: dict[str, int]
    provenance_available: bool
    edges: list[WorkEdgeView]


def history(db: Session, world: World, account_id: UUID, offset: int, limit: int) -> list[RailJobView]:
    member(db, world.id, account_id)
    city = own_city(db, world.id, account_id)
    if world_catalog(db, world).rail is None:
        raise HTTPException(409, 'rail_not_active')
    jobs = list(db.scalars(select(Job).where(Job.world_id == world.id, Job.city_id == city.id,
        Job.kind.in_(work.KINDS)).order_by(Job.started_us.desc(), Job.id).offset(offset).limit(limit)))
    rows = list(db.scalars(select(RailWorkEdge).where(RailWorkEdge.world_id == world.id,
        RailWorkEdge.city_id == city.id, RailWorkEdge.account_id == account_id,
        RailWorkEdge.job_id.in_([j.id for j in jobs])).order_by(RailWorkEdge.ordinal))) if jobs else []
    result = []
    for job in jobs:
        snapshots = [r for r in rows if r.job_id == job.id]
        available = bool(snapshots) and all(r.snapshot_status == 'recorded' for r in snapshots)
        result.append(RailJobView(id=job.id, kind=job.kind, status=job.status, started_us=job.started_us,
            due_us=job.due_us, cost=job.cost, provenance_available=available,
            edges=[WorkEdgeView(track_id=r.track_id,
                a=RailPoint(x=r.a_x, y=r.a_y) if r.a_x is not None and r.a_y is not None else None,
                b=RailPoint(x=r.b_x, y=r.b_y) if r.b_x is not None and r.b_y is not None else None,
                condition_before=r.condition_before) for r in snapshots] if available else []))
    return result


def command(db: Session, world: World, account_id: UUID, key: UUID,
            body: BuildRail | RepairRail) -> CommandResult:
    city, catalog, now = prepare(db, world, account_id, body)
    if catalog.rail is None:
        raise HTTPException(409, 'rail_not_active')
    clock = world_clock(db, world)
    at_us = game_time(clock, now)
    identifier = uuid5(world.id, 'rail-work:' + str(account_id) + ':' + str(key))
    if isinstance(body, BuildRail):
        points: tuple[Point, ...] = tuple((p.x, p.y) for p in body.points)
        try:
            job = work.start_build(db, world, city, catalog, body.plot, identifier, points, at_us)
        except ValueError as error:
            raise HTTPException(422, 'rail_path_invalid') from error
    else:
        job = work.start_repair(db, world, city, catalog, body.plot, identifier, tuple(body.track_ids), at_us)
    clock.revision += 1
    notify(db, city, clock, 'rail_work_started', job.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={'job_id': str(job.id)})


def tracks(db: Session, world: World, account_id: UUID, scope: Literal['own', 'network'],
           offset: int, limit: int) -> list[TrackView]:
    member(db, world.id, account_id)
    city, catalog = own_city(db, world.id, account_id), world_catalog(db, world)
    if catalog.rail is None:
        raise HTTPException(409, 'rail_not_active')
    owners = {city.id}
    if scope == 'network':
        owners.update(p.owner_city_id for p in permissions.current(db, world, beneficiary=city.id)
                      if p.scope == 'network' and p.allowed)
    query = select(RailTrack).where(RailTrack.world_id == world.id,
        RailTrack.catalog_id == world.catalog_id, RailTrack.city_id.in_(owners))
    # Foreign construction reservations and work identifiers remain private.
    query = query.where((RailTrack.city_id == city.id) | RailTrack.commissioned_us.is_not(None))
    rows = db.scalars(query.order_by(RailTrack.a_x, RailTrack.a_y, RailTrack.b_x, RailTrack.b_y)
                      .offset(offset).limit(limit))
    return [TrackView(id=t.id, owner_city_id=t.city_id, owned=t.city_id == city.id,
        a=RailPoint(x=t.a_x, y=t.a_y), b=RailPoint(x=t.b_x, y=t.b_y), condition=t.condition,
        commissioned_us=t.commissioned_us, job_id=t.job_id if t.city_id == city.id else None) for t in rows]
