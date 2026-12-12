"""Authoritative connected train paths and frozen evidence of dispatch consent."""
from uuid import UUID
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.snapshot import fingerprint
from app.content import Catalog
from app.diplomacy.escort_travel import EscortPlan
from app.economy.kernel import project_timeline
from app.exploration.geography import Point
from app.exploration.missions import Mission
from app.exploration.travel import TravelPlan
from app.logistics import permissions
from app.logistics.rail import RailEdge, connected_route
from app.worlds.models import World, WorldClock


def path(db: Session, world: World, city: City, catalog: Catalog, start: Point,
         target: Point, at_us: int) -> tuple[Point, ...]:
    if catalog.rail is None:
        raise HTTPException(409, 'rail_requires_tracks')
    state, _, trace = project_timeline(db, world, city, catalog, at_us)
    if state.time_us != at_us or trace.pending_events:
        raise HTTPException(409, 'catchup_pending')
    if state.plan is None or not any(b.kind == catalog.rail.facility
            and state.plan.operating_factors.get(b.number, 0) > 0 for b in state.buildings):
        raise HTTPException(409, 'rail_station_unavailable')
    rows = permissions.network(db, world, city, catalog)
    return connected_route(start, target,
        [RailEdge((r.a_x, r.a_y), (r.b_x, r.b_y), r.condition) for r in rows],
        minimum_condition=catalog.rail.minimum_condition)


def stamp(db: Session, world: World, city: City, catalog: Catalog, plan: TravelPlan,
          plan_hash: str, at_us: int) -> dict[str, Any]:
    if plan.algorithm != 'rail-travel-1':
        return {}
    rows = permissions.network(db, world, city, catalog)
    indexed = {((r.a_x, r.a_y), (r.b_x, r.b_y)): r for r in rows}
    used = []
    end = plan.follow_end if isinstance(plan, EscortPlan) else plan.turn_index
    for a, b in zip(plan.points[:end], plan.points[1:end + 1]):
        track = indexed.get((min(a, b), max(a, b)))
        if track is None:
            raise RuntimeError('Train dispatch lost an authorized physical edge')
        used.append(track)
    foreign = {r.city_id for r in used if r.city_id != city.id}
    permits = [p for p in permissions.current(db, world, beneficiary=city.id)
               if p.scope == 'network' and p.allowed and p.owner_city_id in foreign]
    if foreign != {p.owner_city_id for p in permits}:
        raise RuntimeError('Train dispatch lost explicit network consent')
    clock = db.get(WorldClock, world.id)
    assert clock is not None
    authorization = {'world_id': str(world.id), 'city_id': str(city.id), 'at_us': at_us,
        'revision': clock.revision, 'tracks': [{'id': str(r.id), 'owner_city_id': str(r.city_id)} for r in used],
        'permits': [{'id': str(p.id), 'revision': p.revision, 'owner_city_id': str(p.owner_city_id)}
                    for p in sorted(permits, key=lambda p: p.owner_city_id)]}
    return {'rail_authorization': authorization,
            'rail_authorization_hash': fingerprint({'plan_hash': plan_hash, 'authorization': authorization})}


def verify(mission: Mission) -> None:
    authorization = mission.operation.get('rail_authorization')
    if (not isinstance(authorization, dict) or authorization.get('world_id') != str(mission.world_id)
            or authorization.get('city_id') != str(mission.city_id) or authorization.get('at_us') != mission.started_us
            or type(authorization.get('revision')) is not int or authorization['revision'] < 0
            or not isinstance(authorization.get('tracks'), list) or not authorization['tracks']
            or fingerprint({'plan_hash': mission.plan_hash, 'authorization': authorization})
                != mission.operation.get('rail_authorization_hash')):
        raise RuntimeError('Train dispatch authorization integrity failure')
    # Permission IDs remain immutable historical evidence after revocation.
    # New quotes check current consent; already accepted journeys keep their lease.
    for row in authorization['tracks']:
        UUID(row['id'])
        UUID(row['owner_city_id'])
