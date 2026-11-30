"""Owner-authorized physical founding; no tile or city credit is granted at dispatch."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid5

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import Balance, City, Ledger, Plot
from app.cities.service import notify, own_city, world_clock
from app.combat.snapshot import fingerprint
from app.content import Catalog, RESOURCE_IDS
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import replan_city
from app.exploration.geography import circle, region, spawn_slots, tile
from app.exploration.mission_queue import plan_adapter
from app.exploration.mission_service import quoted_plan
from app.exploration.mission_stock import refresh_rates
from app.exploration.missions import Mission
from app.exploration.models import CityPosition, Observation
from app.exploration.provisions import Provisions
from app.exploration.schemas import Position
from app.exploration.travel import TravelPlan, initial_supplies
from app.military.service import own_army, prepare
from app.npc.models import Camp
from app.outposts.models import Outpost, OutpostLedger
from app.outposts.operations import founding_goods, limit
from app.outposts.schemas import FoundOutpost, FoundQuote
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import CommandResult
from app.worlds.service import clock_view, member, world_catalog


def slots(db: Session, city: City) -> tuple[int, int]:
    level = (
        db.scalar(
            select(func.max(Plot.level)).where(
                Plot.world_id == city.world_id,
                Plot.city_id == city.id,
                Plot.building == "command_center",
            )
        )
        or 1
    )
    posts = (
        db.scalar(
            select(func.count())
            .select_from(Outpost)
            .where(Outpost.world_id == city.world_id, Outpost.city_id == city.id)
        )
        or 0
    )
    pending = (
        db.scalar(
            select(func.count())
            .select_from(Mission)
            .where(
                Mission.world_id == city.world_id,
                Mission.city_id == city.id,
                Mission.kind == "outpost_found",
                Mission.status != "completed",
                Mission.personnel > 0,
            )
        )
        or 0
    )
    return posts + pending, limit(level)


def legal_tile(
    db: Session,
    world: World,
    catalog: Catalog,
    account_id: UUID,
    kind: str,
    x: int,
    y: int,
    *,
    arrival: bool = False,
) -> None:
    if catalog.outposts is None:
        raise HTTPException(409, "outposts_not_active")
    # Check authorization before querying a hidden tile's occupancy.
    observation = db.get(Observation, (world.id, account_id, x, y))
    if observation is None:
        raise HTTPException(404, "outpost_tile_unknown")
    definition = catalog.outposts.definitions[kind]
    terrain = tile(world.seed, (x, y))
    if (definition.deposits and terrain.resource not in definition.deposits) or (
        definition.terrains and terrain.terrain not in definition.terrains
    ):
        raise HTTPException(409, "outpost_terrain_required")
    if (x, y) in spawn_slots(world.seed) or (
        not arrival
        and any(observation.payload.get(key) is not None for key in ("city", "camp", "outpost"))
    ):
        raise HTTPException(409, "outpost_tile_unavailable")
    # A quote cannot reveal a change of ownership outside current observation.
    # Resolve actual occupancy when the physical escort arrives.
    if arrival and (
        db.scalar(
            select(CityPosition.city_id).where(
                CityPosition.world_id == world.id, CityPosition.x == x, CityPosition.y == y
            )
        )
        is not None
        or db.scalar(select(Camp.id).where(Camp.world_id == world.id, Camp.x == x, Camp.y == y))
        is not None
        or db.scalar(
            select(Outpost.id).where(Outpost.world_id == world.id, Outpost.x == x, Outpost.y == y)
        )
        is not None
    ):
        raise HTTPException(409, "outpost_tile_unavailable")


def planned(
    db: Session, world: World, city: City, catalog: Catalog, body: FoundOutpost, started: int
) -> tuple[TravelPlan, dict[str, int], dict[str, int], int, int]:
    legal_tile(db, world, catalog, city.account_id, body.kind, body.x, body.y)
    assert catalog.outposts is not None and catalog.survival is not None
    used, maximum = slots(db, city)
    if used >= maximum:
        raise HTTPException(409, "outpost_capacity")
    rules = catalog.outposts
    kit, startup = founding_goods(
        rules, body.kind, catalog.survival.food_per_person_hour, world_clock(db, world).speed
    )
    plan = quoted_plan(db, world, city, catalog, body, started)
    plan = replace(
        plan,
        food_per_hour=plan.food_per_hour + rules.crew * catalog.survival.food_per_person_hour,
        cargo_milli=max(0, plan.cargo_milli - rules.crew * rules.crew_bulk_milli),
    )
    if sum(plan.costs.values()) + sum(kit.values()) + sum(startup.values()) > plan.cargo_milli:
        raise HTTPException(409, "mission_cargo_capacity")
    return plan, kit, startup, used, maximum


def quote(db: Session, world: World, account_id: UUID, body: FoundOutpost) -> FoundQuote:
    member(db, world.id, account_id)
    city, catalog = own_city(db, world.id, account_id), world_catalog(db, world)
    plan, kit, startup, used, maximum = planned(
        db, world, city, catalog, body, game_time(world_clock(db, world), datetime.now(UTC))
    )
    assert catalog.outposts is not None
    return FoundQuote(
        army_id=body.army_id,
        target=Position(x=body.x, y=body.y),
        duration_us=plan.duration_us,
        outward_us=sum(plan.durations_us[: plan.turn_index]),
        cost=plan.costs,
        cargo_milli=plan.cargo_milli,
        vision=plan.vision,
        speed=plan.speed,
        modifiers=plan.modifiers,
        kit_milli=kit,
        startup_milli=startup,
        personnel=catalog.outposts.crew,
        personnel_bulk_milli=catalog.outposts.crew * catalog.outposts.crew_bulk_milli,
        used_slots=used,
        maximum_slots=maximum,
    )


def dispatch(
    db: Session, world: World, account_id: UUID, key: UUID, body: FoundOutpost
) -> CommandResult:
    city, catalog, now = prepare(db, world, account_id, body)
    started = game_time(world_clock(db, world), now)
    plan, kit, startup, _, _ = planned(db, world, city, catalog, body, started)
    assert catalog.outposts is not None and catalog.survival is not None
    if catalog.outposts.crew > city.workforce:
        raise HTTPException(409, "insufficient_manpower")
    army = own_army(db, city, body.army_id)
    mid = uuid5(world.id, "outpost_found:" + str(account_id) + ":" + str(key))
    goods = {
        r: kit.get(r, 0) + startup.get(r, 0)
        for r in RESOURCE_IDS
        if kit.get(r, 0) + startup.get(r, 0)
    }
    payload = plan_adapter.dump_python(plan, mode="json")
    army.status = "deployed"
    mission = Mission(
        id=mid,
        world_id=world.id,
        city_id=city.id,
        account_id=account_id,
        army_id=army.id,
        catalog_id=world.catalog_id,
        kind="outpost_found",
        status="outbound",
        started_us=started,
        settled_us=started,
        due_us=started + plan.durations_us[0],
        step=0,
        plan=payload,
        plan_hash=fingerprint(payload),
        supplies=initial_supplies(plan),
        returned={},
        personnel=catalog.outposts.crew,
        loot=goods,
        cargo_reason="mission_cargo_return",
        operation={"kind": body.kind, "name": body.name, "kit": kit, "startup": startup},
    )
    from app.logistics.routing import stamp
    mission.operation = {**mission.operation, **stamp(db, world, city, catalog, plan, mission.plan_hash, started)}
    db.add(mission)
    db.flush()
    state = replan_city(db, world, city, catalog)
    assert state.plan is not None
    if state.population - state.mobilized < catalog.survival.minimum_population:
        raise HTTPException(409, "insufficient_manpower")
    costs = {r: goods.get(r, 0) + plan.costs.get(r, 0) for r in RESOURCE_IDS}
    civilian_target = state.plan.food_need * state.reserve_hours * state.speed * Q
    protected = max(0, civilian_target - state.plan.buffers["food"].remaining)
    if state.stocks["food"] - protected < costs["food"] * Q:
        raise HTTPException(409, "mission_insufficient_supplies")
    for resource, amount in costs.items():
        balance = db.get(Balance, (world.id, city.id, resource))
        if balance is None or balance.amount < amount:
            raise HTTPException(409, "insufficient_resources")
        balance.amount -= amount
        if amount:
            db.add(
                Ledger(
                    world_id=world.id,
                    city_id=city.id,
                    resource=resource,
                    delta=-amount,
                    reason="outpost_founding_reservation",
                    correlation_id=mid,
                    game_us=started,
                )
            )
    db.flush()
    replan_city(db, world, city, catalog)
    clock = world_clock(db, world)
    clock.revision += 1
    notify(db, city, clock, "mission_dispatched", mid)
    return CommandResult(
        world_id=world.id, clock=clock_view(clock, now), result={"mission_id": str(mid)}
    )


def arrive(
    db: Session, world: World, city: City, catalog: Catalog, mission: Mission, stock: Provisions
) -> None:
    assert catalog.outposts is not None
    from app.exploration.mission_queue import decode

    plan = decode(mission)
    x, y = plan.points[mission.step]
    data = mission.operation
    try:
        legal_tile(db, world, catalog, city.account_id, data["kind"], x, y, arrival=True)
    except HTTPException:
        mission.outcome = "outpost_site_unavailable"
        return
    used, maximum = slots(db, city)
    required = {r: data["kit"].get(r, 0) + data["startup"].get(r, 0) for r in RESOURCE_IDS}
    if (
        used > maximum
        or mission.personnel != catalog.outposts.crew
        or any(mission.loot.get(r, 0) < amount for r, amount in required.items())
    ):
        mission.outcome = "outpost_founding_failed"
        return
    oid = uuid5(mission.id, "outpost")
    remote = Outpost(
        id=oid,
        world_id=world.id,
        city_id=city.id,
        account_id=city.account_id,
        catalog_id=world.catalog_id,
        name=data["name"],
        kind=data["kind"],
        x=x,
        y=y,
        region=region((x, y)),
        deposit=tile(world.seed, (x, y)).resource,
        level=1,
        crew=mission.personnel,
        created_us=mission.settled_us,
        settled_us=mission.settled_us,
        stocks={r: data["startup"].get(r, 0) * Q for r in RESOURCE_IDS},
        budget={},
    )
    db.add(remote)
    db.flush()
    for resource, amount in data["startup"].items():
        if amount:
            db.add(
                OutpostLedger(
                    world_id=world.id,
                    outpost_id=oid,
                    resource=resource,
                    delta=amount,
                    reason="founding_supply",
                    correlation_id=mission.id,
                    game_us=mission.settled_us,
                )
            )
    mission.loot = {
        r: amount - required.get(r, 0)
        for r, amount in mission.loot.items()
        if amount > required.get(r, 0)
    }
    mission.personnel, mission.outpost_id, mission.outcome = 0, oid, "outpost_founded"
    refresh_rates(db, world, catalog, mission, stock)
    db.flush()
    replan_city(db, world, city, catalog)
    from app.exploration.service import observe

    observe(
        db,
        world,
        city.account_id,
        circle((x, y), catalog.outposts.definitions[remote.kind].vision),
        mission.settled_us,
    )
