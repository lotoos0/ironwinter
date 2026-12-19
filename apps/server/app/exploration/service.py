"""Placement and intelligence. Call mutation services while holding the world lock."""
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.cities.models import City
from app.exploration.geography import Point, circle, region, spawn_slots, tile
from app.exploration.models import CityPosition, Observation
from app.content import Catalog
from app.exploration.rules import ExplorationRules
from app.exploration.schemas import CampContact, Contact, MapView, OutpostContact, Position, TileIntel, TileView
from app.outposts.models import Outpost
from app.npc.models import Camp
from app.simulation.clock import game_time
from app.worlds.models import Membership, World, WorldClock


def place_city(db: Session, world: World, city: City, rules: ExplorationRules, game_us: int) -> CityPosition:
    occupied = {(p.x, p.y) for p in db.scalars(select(CityPosition).where(CityPosition.world_id == world.id))}
    point = next((p for p in spawn_slots(world.seed) if p not in occupied), None)
    if point is None:
        raise HTTPException(409, "world_full")
    position = CityPosition(world_id=world.id, city_id=city.id, account_id=city.account_id, x=point[0], y=point[1])
    city.region = region(point)
    db.add(position)
    db.flush()
    observe(db, world, city.account_id, circle(point, rules.city_vision), game_us)
    return position


def contacts(db: Session, world: World, points: set[Point]) -> dict[Point, Contact]:
    if not points:
        return {}
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    rows = db.execute(select(CityPosition, City.name, Membership.faction).join(City, City.id == CityPosition.city_id)
        .join(Membership, (Membership.world_id == CityPosition.world_id) & (Membership.account_id == CityPosition.account_id))
        .where(CityPosition.world_id == world.id, CityPosition.x.between(min(xs), max(xs)), CityPosition.y.between(min(ys), max(ys))))
    return {(p.x, p.y): Contact(city_id=p.city_id, name=name, faction=faction)
            for p, name, faction in rows if (p.x, p.y) in points}


def camp_contacts(db: Session, world: World, points: set[Point]) -> dict[Point,CampContact]:
    if not points:
        return {}
    xs,ys=[p[0] for p in points],[p[1] for p in points]
    camps=list(db.scalars(select(Camp).where(Camp.world_id==world.id,Camp.x.between(min(xs),max(xs)),Camp.y.between(min(ys),max(ys)))))
    result = {}
    for c in camps:
        if (c.x,c.y) not in points:
            continue
        remaining = maximum = None
        if c.kind=="industrial_colossus":
            from app.worlds.service import world_catalog
            catalog = world_catalog(db,world)
            assert catalog.military is not None and catalog.npc is not None
            remaining = sum(s["count"]*catalog.military.units[s["unit"]].hp*1000-s["wound_milli"] for s in c.units)
            maximum = sum(count*catalog.military.units[unit].hp*1000 for unit,count in catalog.npc.camps[c.kind].units.items())
        result[(c.x,c.y)] = CampContact(id=c.id,kind=c.kind,phase=c.phase,stage=c.stage,generation=c.generation,
            units={s["unit"]:s["count"] for s in c.units},next_change_us=c.next_us,remaining_hp_milli=remaining,maximum_hp_milli=maximum)
    return result


def outpost_contacts(db: Session, world: World, points: set[Point], at_us: int) -> dict[Point, OutpostContact]:
    if not points:
        return {}
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    rows = db.execute(select(Outpost, City.name, Membership.faction).join(City,
        (City.world_id == Outpost.world_id) & (City.id == Outpost.city_id)).join(Membership,
        (Membership.world_id == Outpost.world_id) & (Membership.account_id == Outpost.account_id)).where(
        Outpost.world_id == world.id, Outpost.created_us <= at_us,
        Outpost.x.between(min(xs), max(xs)), Outpost.y.between(min(ys), max(ys))))
    return {(p.x, p.y): OutpostContact(id=p.id, name=p.name, kind=p.kind, level=p.level,
        owner=Contact(city_id=p.city_id, name=name, faction=faction))
        for p, name, faction in rows if (p.x, p.y) in points}


def intelligence(world: World, point: Point, known_contacts: dict[Point, Contact], known_camps: dict[Point,CampContact],
                 known_outposts: dict[Point, OutpostContact] | None = None) -> TileIntel:
    terrain = tile(world.seed, point)
    return TileIntel(terrain=terrain.terrain, resource=terrain.resource, city=known_contacts.get(point),
        camp=known_camps.get(point),outpost=(known_outposts or {}).get(point))


def observe(db: Session, world: World, account_id: UUID, points: set[Point], game_us: int) -> None:
    if not points or len(points) > 4096 or game_us < 0 or any(not 0 <= c < 256 for p in points for c in p):
        raise ValueError("Invalid observation extent/time")
    known = contacts(db, world, points)
    camps = camp_contacts(db,world,points)
    posts = outpost_contacts(db,world,points,game_us)
    statement = insert(Observation).values([{"world_id":world.id, "account_id":account_id, "x":x, "y":y,
        "observed_us":game_us, "payload":intelligence(world, (x, y), known,camps,posts).model_dump(mode="json")}
        for x, y in sorted(points)])
    db.execute(statement.on_conflict_do_update(index_elements=[Observation.world_id, Observation.account_id, Observation.x, Observation.y],
        set_={"observed_us": statement.excluded.observed_us, "payload": statement.excluded.payload},
        where=Observation.observed_us <= statement.excluded.observed_us))


def map_view(db: Session, world: World, account_id: UUID, catalog: Catalog,
             x: int | None, y: int | None, width: int, height: int) -> MapView:
    rules = catalog.exploration
    if rules is None:
        raise HTTPException(409, "exploration_not_active")
    position = db.scalar(select(CityPosition).where(CityPosition.world_id == world.id, CityPosition.account_id == account_id))
    if position is None:
        raise HTTPException(404, "city_not_found")
    origin = (position.x, position.y)
    left = max(0, min(rules.size - width, origin[0] - width // 2)) if x is None else x
    top = max(0, min(rules.size - height, origin[1] - height // 2)) if y is None else y
    if left + width > rules.size or top + height > rules.size:
        raise HTTPException(422, "map_bounds")
    extent = {(cx, cy) for cy in range(top, top + height) for cx in range(left, left + width)}
    visible = circle(origin, rules.city_vision) & extent
    clock = db.get(WorldClock, world.id)
    assert clock is not None
    now = game_time(clock, datetime.now(UTC))
    catching_up=False
    if catalog.npc is not None:
        from app.npc.timeline import next_event
        event = next_event(db, world, catalog)
        if event is not None and event.due_us<=now:
            now=max(0,event.due_us-1)
            catching_up=True
    from app.exploration.missions import Mission
    from app.exploration.mission_queue import decode
    from app.exploration.mission_stock import current_vision
    if catalog.outposts is not None:
        for post in db.scalars(select(Outpost).where(Outpost.world_id == world.id,
                Outpost.account_id == account_id, Outpost.created_us <= now)):
            visible |= circle((post.x, post.y), catalog.outposts.definitions[post.kind].vision) & extent
    for mission in db.scalars(select(Mission).where(Mission.world_id == world.id, Mission.account_id == account_id,
            Mission.status != "completed", Mission.due_us > now)):
        plan = decode(mission)
        radius = current_vision(db, world, catalog, mission)
        if radius:
            visible |= circle(plan.points[mission.step], radius) & extent
    current_contacts = contacts(db, world, visible)
    current_camps = camp_contacts(db,world,visible)
    current_outposts = outpost_contacts(db,world,visible,now)
    history = {(o.x, o.y): o for o in db.scalars(select(Observation).where(
        Observation.world_id == world.id, Observation.account_id == account_id,
        Observation.x.between(left, left + width - 1), Observation.y.between(top, top + height - 1)))}
    tiles = []
    for point in sorted(extent, key=lambda p: (p[1], p[0])):
        previous = history.get(point)
        if point in visible:
            view = TileView(x=point[0], y=point[1], visibility="visible", observed_us=now,
                            intel=intelligence(world, point, current_contacts,current_camps,current_outposts))
        elif previous:
            view = TileView(x=point[0], y=point[1], visibility="explored", observed_us=previous.observed_us,
                            intel=TileIntel.model_validate(previous.payload))
        else:
            view = TileView(x=point[0], y=point[1], visibility="unknown", observed_us=None, intel=None)
        tiles.append(view)
    return MapView(size=rules.size, region_size=rules.region_size, origin=Position(x=origin[0], y=origin[1]), game_us=now, tiles=tiles,catching_up=catching_up)
