"""Physical owned outpost operations, serialized with the shared world timeline."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid5

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import Balance, City, Ledger, Plot
from app.cities.service import notify, own_city, world_clock
from app.combat.snapshot import fingerprint
from app.content import Catalog, RESOURCE_IDS, scaled
from app.economy.engine import INVENTORY_DENOMINATOR as Q, ceil_div
from app.economy.kernel import replan_city
from app.exploration.mission_queue import decode, plan_adapter
from app.exploration.mission_schemas import DispatchScout
from app.exploration.mission_service import quoted_plan
from app.exploration.missions import Mission
from app.exploration.provisions import Provisions
from app.exploration.schemas import Position
from app.exploration.travel import TravelPlan, initial_supplies
from app.military.service import own_army, prepare
from app.outposts.models import Outpost
from app.outposts.operations import collect, supply, upgrade
from app.outposts.persistence import load, save, settle
from app.outposts.schemas import OutpostOrder, OutpostOrderQuote
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import CommandResult
from app.worlds.service import clock_view, member, world_catalog

TRANSFER_KINDS = {"outpost_supply", "outpost_collect", "outpost_upgrade"}


def own_post(
    db: Session, world: World, catalog: Catalog, account_id: UUID, post_id: UUID
) -> Outpost:
    member(db, world.id, account_id)
    if catalog.outposts is None:
        raise HTTPException(409, "outposts_not_active")
    post = db.get(Outpost, post_id)
    if post is None or (post.world_id, post.account_id) != (world.id, account_id):
        raise HTTPException(404, "outpost_not_found")
    return post


def command_level(db: Session, city: City) -> int:
    return (
        db.scalar(
            select(func.max(Plot.level)).where(
                Plot.world_id == city.world_id,
                Plot.city_id == city.id,
                Plot.building == "command_center",
            )
        )
        or 1
    )


def planned(
    db: Session, world: World, city: City, catalog: Catalog, body: OutpostOrder, now_us: int
) -> tuple[Outpost, TravelPlan, dict[str, int]]:
    post = own_post(db, world, catalog, city.account_id, body.outpost_id)
    assert catalog.outposts is not None
    goods = dict(body.goods)
    if body.operation == "supply":
        allowed = supply_resources(catalog, post)
        if any(amount and resource not in allowed for resource, amount in goods.items()):
            raise HTTPException(422, "outpost_supply_resource")
    if body.operation == "upgrade":
        if body.target_level != post.level + 1 or body.target_level > min(
            catalog.outposts.maximum_level, command_level(db, city)
        ):
            raise HTTPException(409, "outpost_upgrade_prerequisites")
        goods = {
            r: scaled(a * 1000, body.target_level, 155)
            for r, a in catalog.outposts.definitions[post.kind].cost.items()
        }
    plan = quoted_plan(
        db, world, city, catalog, DispatchScout(army_id=body.army_id, x=post.x, y=post.y), now_us
    )
    if sum(goods.values()) + sum(plan.costs.values()) > plan.cargo_milli:
        raise HTTPException(409, "mission_cargo_capacity")
    return post, plan, goods


def supply_resources(catalog: Catalog, post: Outpost) -> list[str]:
    assert catalog.outposts is not None
    definition = catalog.outposts.definitions[post.kind]
    allowed = {"food", *definition.inputs_per_hour}
    if definition.heating_coal_per_hour:
        allowed.add("coal")
    return [r for r in RESOURCE_IDS if r in allowed]


def quote(db: Session, world: World, account_id: UUID, body: OutpostOrder) -> OutpostOrderQuote:
    member(db, world.id, account_id)
    city, catalog = own_city(db, world.id, account_id), world_catalog(db, world)
    post, plan, goods = planned(
        db, world, city, catalog, body, game_time(world_clock(db, world), datetime.now(UTC))
    )
    return OutpostOrderQuote(
        army_id=body.army_id,
        outpost_id=post.id,
        operation=body.operation,
        goods_milli=goods,
        target_level=body.target_level,
        target=Position(x=post.x, y=post.y),
        duration_us=plan.duration_us,
        outward_us=sum(plan.durations_us[: plan.turn_index]),
        cost=plan.costs,
        cargo_milli=plan.cargo_milli,
        vision=plan.vision,
        speed=plan.speed,
        modifiers=plan.modifiers,
    )


def dispatch(
    db: Session, world: World, account_id: UUID, key: UUID, body: OutpostOrder
) -> CommandResult:
    city, catalog, now = prepare(db, world, account_id, body)
    started = game_time(world_clock(db, world), now)
    post, plan, goods = planned(db, world, city, catalog, body, started)
    army = own_army(db, city, body.army_id)
    kind: Literal["outpost_supply", "outpost_collect", "outpost_upgrade"] = (
        "outpost_supply"
        if body.operation == "supply"
        else "outpost_collect"
        if body.operation == "collect"
        else "outpost_upgrade"
    )
    mid = uuid5(world.id, kind + ":" + str(account_id) + ":" + str(key))
    army.status = "deployed"
    db.flush()
    state = replan_city(db, world, city, catalog)
    assert state.plan is not None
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
                    reason="outpost_transfer_reservation",
                    correlation_id=mid,
                    game_us=started,
                )
            )
    payload = plan_adapter.dump_python(plan, mode="json")
    mission = Mission(
        id=mid,
        world_id=world.id,
        city_id=city.id,
        account_id=account_id,
        army_id=army.id,
        catalog_id=world.catalog_id,
        kind=kind,
        status="outbound",
        started_us=started,
        settled_us=started,
        due_us=started + plan.durations_us[0],
        step=0,
        plan=payload,
        plan_hash=fingerprint(payload),
        supplies=initial_supplies(plan),
        returned={},
        outpost_id=post.id,
        loot=goods,
        operation={"target_level": body.target_level},
        cargo_reason="outpost_collection"
        if body.operation == "collect"
        else "mission_cargo_return",
    )
    from app.logistics.routing import stamp
    mission.operation = {**mission.operation, **stamp(db, world, city, catalog, plan, mission.plan_hash, started)}
    db.add(mission)
    db.flush()
    replan_city(db, world, city, catalog)
    clock = world_clock(db, world)
    clock.revision += 1
    notify(db, city, clock, "mission_dispatched", mid)
    return CommandResult(
        world_id=world.id, clock=clock_view(clock, now), result={"mission_id": str(mid)}
    )


def destination(db: Session, world: World, mission: Mission) -> Outpost | None:
    post = db.get(Outpost, mission.outpost_id) if mission.outpost_id else None
    if post is None or (post.world_id, post.city_id, post.account_id) != (
        world.id,
        mission.city_id,
        mission.account_id,
    ):
        return None
    return post


def settle_destination(
    db: Session, world: World, catalog: Catalog, mission: Mission, *, max_segments: int
) -> bool:
    """Bound remote catch-up BEFORE consuming or advancing the mission's arrival step."""
    if (
        mission.kind not in TRANSFER_KINDS
        or mission.status != "outbound"
        or mission.recall_requested_us is not None
        or mission.step + 1 != decode(mission).turn_index
    ):
        return False
    post = destination(db, world, mission)
    return (
        settle(db, world, catalog, post, mission.due_us, max_segments=max_segments)
        if post
        else False
    )


def arrive(
    db: Session, world: World, city: City, catalog: Catalog, mission: Mission, stock: Provisions
) -> None:
    post = destination(db, world, mission)
    if post is None:
        mission.outcome = "outpost_site_unavailable"
        return
    assert catalog.outposts is not None and catalog.survival is not None and catalog.npc is not None
    state = load(world, catalog, post)
    if state.time_us != mission.settled_us:
        raise RuntimeError("Remote transfer skipped its exact arrival boundary")
    cargo = dict(mission.loot)
    if mission.kind == "outpost_supply":
        accepted = supply(state, catalog.outposts.definitions[state.kind], cargo)
        mission.outcome = "outpost_supplied" if any(accepted.values()) else "outpost_storage_full"
        reason = "supply"
    elif mission.kind == "outpost_collect":
        used = ceil_div(sum(mission.supplies.values()), Q) + sum(cargo.values())
        loaded = collect(
            state,
            catalog.outposts,
            catalog.survival.food_per_person_hour,
            world_clock(db, world).speed,
            max(0, stock.cargo_milli - used),
            catalog.npc.loot_priority,
        )
        for resource, amount in loaded.items():
            cargo[resource] = cargo.get(resource, 0) + amount
        mission.outcome = "outpost_collected" if loaded else "outpost_nothing_collectable"
        reason = "collection"
    else:
        target = mission.operation.get("target_level")
        if type(target) is not int:
            raise RuntimeError("Missing delivered upgrade target")
        upgraded = upgrade(state, catalog.outposts, target, command_level(db, city), cargo)
        mission.outcome = "outpost_upgraded" if upgraded else "outpost_upgrade_cancelled"
        reason = "upgrade"
    mission.loot = {r: a for r, a in cargo.items() if a}
    save(db, post, state, reason=reason, correlation_id=mission.id)
    db.flush()
    from app.exploration.geography import circle
    from app.exploration.service import observe

    observe(
        db,
        world,
        city.account_id,
        circle((post.x, post.y), catalog.outposts.definitions[post.kind].vision),
        mission.settled_us,
    )
