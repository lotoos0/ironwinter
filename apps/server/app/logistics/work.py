"""Paid track reservations and exact city-work completion; caller holds the world lock."""
from uuid import UUID, uuid5

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import City, Plot
from app.content import Catalog
from app.economy.engine import INVENTORY_DENOMINATOR as Q, State, Trace, ceil_div, change_stock
from app.economy.kernel import replan_city
from app.economy.persistence import load_state, save_state
from app.exploration.models import CityPosition, Observation
from app.exploration.geography import Point
from app.logistics.models import RailTrack
from app.logistics import history, permissions
from app.logistics.rail import RailEdge, connected_route, validate_path
from app.outposts.models import Outpost
from app.simulation.models import Job, ScheduledEvent
from app.worlds.models import World

KINDS = ('rail', 'rail_repair')


def station(db: Session, world: World, city: City, catalog: Catalog, plot_number: int, at_us: int, *, projected: State | None = None) -> Plot:
    if catalog.rail is None:
        raise HTTPException(409, 'rail_not_active')
    state = projected if projected is not None else load_state(db, world, city, catalog)
    if state.time_us != at_us:
        raise ValueError('Rail work requires the exact settled city time')
    plot = db.get(Plot, (world.id, city.id, plot_number))
    if (plot is None or plot.building != catalog.rail.facility or plot.level < 1
            or state.plan is None or state.plan.operating_factors.get(plot_number, 0) <= 0):
        raise HTTPException(409, 'rail_station_unavailable')
    if db.scalar(select(Job.id).where(Job.world_id == world.id, Job.city_id == city.id,
            Job.plot_number == plot_number, Job.status == 'active', Job.kind.in_(KINDS))):
        raise HTTPException(409, 'rail_station_busy')
    active = db.scalar(select(func.count()).select_from(Job).where(Job.world_id == world.id,
        Job.city_id == city.id, Job.status == 'active', Job.kind.in_((*KINDS, 'construction', 'repair')))) or 0
    command_level = max((b.level for b in state.buildings if b.kind == 'command_center'), default=1)
    if active >= command_level * catalog.construction.parallel_per_command_level:
        raise HTTPException(409, 'construction_capacity')
    return plot


def reserve(db: Session, world: World, city: City, catalog: Catalog, plot: Plot, identifier: UUID,
            at_us: int, kind: str, cost: dict[str, int], seconds: int) -> Job:
    if (kind not in KINDS or city.world_id != world.id or plot.city_id != city.id
            or plot.world_id != world.id or type(seconds) is not int or seconds < 1):
        raise ValueError('Invalid rail work reservation')
    state = load_state(db, world, city, catalog)
    if state.time_us != at_us or any(state.stocks[r] // Q < amount for r, amount in cost.items()):
        raise HTTPException(409, 'insufficient_resources')
    trace = Trace()
    for resource, amount in cost.items():
        if amount:
            change_stock(state, resource, -amount * Q, 'rail_work_reserved', trace)
    save_state(db, world, city, catalog, state, trace, identifier)
    job = Job(id=identifier, world_id=world.id, city_id=city.id, plot_number=plot.number,
        building=plot.building, target_level=plot.level, status='active', started_us=at_us,
        due_us=at_us + seconds * 1000000, cost=cost, kind=kind,
        remaining_work_us=seconds * 1000000, work_residual=0)
    db.add(job)
    db.add(ScheduledEvent(world_id=world.id, job_id=identifier, due_us=job.due_us, priority=0, done=False))
    db.flush()
    return job


def build_edges(db: Session, world: World, city: City, catalog: Catalog,
                points: tuple[Point, ...]) -> list[RailEdge]:
    assert catalog.rail is not None
    if not isinstance(points, tuple) or not 2 <= len(points) <= catalog.rail.maximum_order_edges + 1:
        raise HTTPException(422, 'rail_path_limit')
    validate_path(points, points[0], points[-1])
    if len(points) - 1 > catalog.rail.maximum_order_edges:
        raise HTTPException(422, 'rail_path_limit')
    existing = list(db.scalars(select(RailTrack).where(RailTrack.world_id == world.id)))
    owned = [row for row in existing if row.city_id == city.id]
    if len(owned) + len(points) - 1 > catalog.rail.maximum_edges:
        raise HTTPException(409, 'rail_capacity')
    home = db.get(CityPosition, (world.id, city.id))
    if home is None:
        raise RuntimeError('Rail owner has no world position')
    if points[0] != (home.x, home.y):
        try:
            connected_route((home.x, home.y), points[0],
                [RailEdge((r.a_x, r.a_y), (r.b_x, r.b_y), r.condition)
                 for r in permissions.network(db, world, city, catalog)],
                minimum_condition=catalog.rail.minimum_condition)
        except ValueError as error:
            raise HTTPException(409, 'rail_requires_tracks') from error
    blocked = {(r.a_x, r.a_y, r.b_x, r.b_y) for r in existing}
    edges = [RailEdge(a, b, 0) for a, b in zip(points, points[1:])]
    for point in points:
        if db.get(Observation, (world.id, city.account_id, *point)) is None:
            raise HTTPException(409, 'rail_path_unavailable')
        land_owners = set(db.scalars(select(CityPosition.city_id).where(CityPosition.world_id == world.id,
            CityPosition.x == point[0], CityPosition.y == point[1], CityPosition.city_id != city.id)))
        land_owners.update(db.scalars(select(Outpost.city_id).where(Outpost.world_id == world.id,
            Outpost.x == point[0], Outpost.y == point[1], Outpost.city_id != city.id)))
        if any(not permissions.allowed(db, world, owner, city.id, 'endpoint') for owner in land_owners):
            raise HTTPException(409, 'rail_path_unavailable')
    if any((*edge.key[0], *edge.key[1]) in blocked for edge in edges):
        raise HTTPException(409, 'rail_edge_reserved')
    return edges


def build_cost(catalog: Catalog, count: int) -> tuple[dict[str, int], int]:
    assert catalog.rail is not None
    return ({r: v * 1000 * count for r, v in catalog.rail.edge_cost.items()},
            catalog.rail.edge_seconds * count)


def start_build(db: Session, world: World, city: City, catalog: Catalog, plot_number: int,
                identifier: UUID, points: tuple[Point, ...], at_us: int) -> Job:
    plot = station(db, world, city, catalog, plot_number, at_us)
    edges = build_edges(db, world, city, catalog, points)
    cost, seconds = build_cost(catalog, len(edges))
    job = reserve(db, world, city, catalog, plot, identifier, at_us, 'rail',
        cost, seconds)
    tracks = []
    for index, edge in enumerate(edges):
        a, b = edge.key
        track = RailTrack(id=uuid5(identifier, str(index)), world_id=world.id, city_id=city.id,
            account_id=city.account_id, catalog_id=world.catalog_id, a_x=a[0], a_y=a[1], b_x=b[0], b_y=b[1],
            condition=0, created_us=at_us, commissioned_us=None, job_id=job.id)
        db.add(track)
        tracks.append(track)
    db.flush()
    history.record(db, world, city, job, tracks)
    replan_city(db, world, city, catalog)
    return job


def repair_tracks(db: Session, world: World, city: City, catalog: Catalog,
                  track_ids: tuple[UUID, ...]) -> list[RailTrack]:
    assert catalog.rail is not None
    if not track_ids or len(set(track_ids)) != len(track_ids) or len(track_ids) > catalog.rail.maximum_order_edges:
        raise HTTPException(422, 'rail_path_limit')
    tracks = list(db.scalars(select(RailTrack).where(RailTrack.world_id == world.id,
        RailTrack.city_id == city.id, RailTrack.account_id == city.account_id,
        RailTrack.catalog_id == world.catalog_id, RailTrack.id.in_(track_ids))))
    if len(tracks) != len(track_ids):
        raise HTTPException(404, 'rail_not_found')
    if any(t.commissioned_us is None or t.job_id is not None or t.condition == 1000 for t in tracks):
        raise HTTPException(409, 'rail_repair_unavailable')
    return tracks


def repair_cost(catalog: Catalog, tracks: list[RailTrack]) -> tuple[dict[str, int], int]:
    assert catalog.rail is not None
    missing = sum(1000 - t.condition for t in tracks)
    cost = {r: max(1, ceil_div(v * 1000 * missing * catalog.rail.repair_percent, 100000))
            for r, v in catalog.rail.edge_cost.items()}
    return cost, max(60, ceil_div(catalog.rail.edge_seconds * missing, 1000))


def start_repair(db: Session, world: World, city: City, catalog: Catalog, plot_number: int,
                 identifier: UUID, track_ids: tuple[UUID, ...], at_us: int) -> Job:
    plot = station(db, world, city, catalog, plot_number, at_us)
    tracks = repair_tracks(db, world, city, catalog, track_ids)
    cost, seconds = repair_cost(catalog, tracks)
    job = reserve(db, world, city, catalog, plot, identifier, at_us, 'rail_repair', cost, seconds)
    for track in tracks:
        track.job_id = job.id
    db.flush()
    history.record(db, world, city, job, tracks)
    replan_city(db, world, city, catalog)
    return job


def complete(db: Session, world: World, city: City, job: Job, at_us: int) -> None:
    tracks = list(db.scalars(select(RailTrack).where(RailTrack.world_id == world.id,
        RailTrack.city_id == city.id, RailTrack.job_id == job.id)))
    if not tracks or job.kind not in KINDS or job.world_id != world.id or job.city_id != city.id:
        raise RuntimeError('Rail completion does not match owned reserved infrastructure')
    history.verify(db, world, city, job, tracks)
    for track in tracks:
        if (track.account_id != city.account_id or track.catalog_id != world.catalog_id
                or at_us < track.created_us or (job.kind == 'rail') != (track.commissioned_us is None)):
            raise RuntimeError('Invalid rail commissioning state')
        track.condition = 1000
        track.commissioned_us = track.commissioned_us if track.commissioned_us is not None else at_us
        track.job_id = None


def cancel(db: Session, world: World, city: City, job: Job) -> None:
    tracks = list(db.scalars(select(RailTrack).where(RailTrack.world_id == world.id,
        RailTrack.city_id == city.id, RailTrack.job_id == job.id)))
    if not tracks or job.kind not in KINDS:
        raise RuntimeError('Rail cancellation has no reserved infrastructure')
    history.verify(db, world, city, job, tracks)
    for track in tracks:
        if track.commissioned_us is None:
            db.delete(track)
        else:
            track.job_id = None
