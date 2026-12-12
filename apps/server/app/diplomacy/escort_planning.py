"""Private convoy projections inside a settled world transaction."""
from collections.abc import Iterator
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.cities.models import City
from app.diplomacy.escort_permissions import permitted
from app.worlds.service import world_catalog
from app.exploration.geography import Point
from app.exploration.mission_queue import decode
from app.exploration.mission_schemas import DispatchScout
from app.exploration.mission_service import quoted_plan
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.exploration.provisions import consume_carried
from app.exploration.travel import TravelPlan
from app.logistics.disruption import waiting_since
from app.worlds.models import World


def windows(target: Mission, limit: int) -> Iterator[tuple[Point, int, int]]:
    plan = decode(target)
    stock, carried = stock_state(target, plan), dict(target.supplies)
    start, end = target.settled_us, target.due_us
    yield plan.points[target.step], start, end
    if plan.algorithm == 'rail-travel-1' and waiting_since(target) is not None:
        return
    for step in range(target.step + 1, min(len(plan.durations_us), target.step + limit + 1)):
        carried = consume_carried(stock, carried, end - start)
        start, end = end, end + plan.durations_us[step] * (2 if stock.slow else 1)
        yield plan.points[step], start, end


def approach(db: Session, world: World, provider: City, army_id: UUID,
             convoy_id: UUID, now_us: int) -> tuple[UUID, TravelPlan]:
    target = db.get(Mission, convoy_id)
    if target is None or target.world_id != world.id:
        raise HTTPException(404, 'convoy_unavailable')
    grant = permitted(db, world, target, provider)
    if grant is None or not target.settled_us <= now_us < target.due_us or grant.issued_us > now_us:
        raise HTTPException(404, 'convoy_unavailable')
    catalog = world_catalog(db, world)
    rules = catalog.escort
    assert rules is not None
    stops = list(windows(target, rules.maximum_rendezvous_steps))
    for index, ((x, y), start, end) in enumerate(stops):
        try:
            plan = quoted_plan(db, world, provider, catalog, DispatchScout(army_id=army_id, x=x, y=y),
                now_us, escort_window=(start, end), escort_stops=tuple(stops[index+1:]),
                maximum_wait_us=rules.maximum_wait_seconds * 1_000_000)
        except HTTPException as error:
            if error.detail in {'mission_same_tile', 'mission_cargo_capacity', 'rail_requires_tracks'}:
                continue
            raise
        except ValueError as error:
            if str(error) in {'rendezvous_unreachable', 'rendezvous_wait_limit'}:
                continue
            raise
        return grant.id, plan
    raise HTTPException(409, 'escort_no_rendezvous')


def reserve(db: Session, world: World, provider: City, army_id: UUID, convoy_id: UUID,
            now_us: int, key: UUID) -> Mission:
    """Reserve inside the caller's locked, settled provider command transaction."""
    from app.diplomacy.escort_models import EscortOrder
    from app.exploration.mission_service import launch
    from app.military.service import own_army

    grant, plan = approach(db, world, provider, army_id, convoy_id, now_us)
    convoy = db.get(Mission, convoy_id)
    assert convoy is not None
    trip = launch(db, world, provider, world_catalog(db, world), provider.account_id,
                  own_army(db, provider, army_id), key, plan, now_us, kind='escort')
    x, y = plan.points[plan.turn_index]
    db.add(EscortOrder(world_id=world.id, mission_id=trip.id, city_id=provider.id,
        account_id=provider.account_id, army_id=army_id, catalog_id=world.catalog_id,
        issued_us=now_us, plan_hash=trip.plan_hash, permission_id=grant,
        convoy_mission_id=convoy.id, convoy_city_id=convoy.city_id,
        convoy_account_id=convoy.account_id, convoy_army_id=convoy.army_id,
        convoy_kind=convoy.kind, convoy_started_us=convoy.started_us,
        convoy_plan_hash=convoy.plan_hash,
        convoy_route_hash=convoy.return_plan_hash if convoy.return_plan else convoy.plan_hash,
        convoy_step=convoy.step, convoy_settled_us=convoy.settled_us, convoy_due_us=convoy.due_us,
        convoy_status=convoy.status, x=x, y=y))
    db.flush()
    return trip
