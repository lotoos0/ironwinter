"""Owner-scoped pure stock projection, bounded by unapplied shared-world events."""

from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.service import own_city, world_clock
from app.content import Catalog, RESOURCE_IDS, scaled
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.npc.timeline import next_event
from app.outposts.engine import advance, capacity, outputs, plan
from app.outposts.founding import slots
from app.outposts.models import Outpost
from app.outposts.operations import reserves
from app.outposts.persistence import load
from app.outposts.schemas import OutpostHistory, OutpostKind, OutpostView
from app.outposts.transfers import command_level, supply_resources
from app.simulation.clock import game_time
from app.weather.engine import HOUR_US
from app.worlds.models import World
from app.worlds.service import member, world_catalog


def view(
    world: World,
    catalog: Catalog,
    post: Outpost,
    now_us: int,
    speed: int,
    level: int,
    boundary_us: int | None,
) -> OutpostView:
    assert catalog.outposts is not None and catalog.survival is not None
    state = load(world, catalog, post)
    target = min(now_us, boundary_us - 1) if boundary_us is not None else now_us
    advance(
        state,
        catalog.outposts.definitions[state.kind],
        catalog.survival.food_per_person_hour,
        max(state.time_us, target),
    )
    budget = state.plan or plan(
        state, catalog.outposts.definitions[state.kind], catalog.survival.food_per_person_hour
    )
    protected = reserves(
        catalog.outposts,
        catalog.outposts.definitions[state.kind],
        catalog.survival.food_per_person_hour,
        speed,
        state.crew,
    )
    produced = outputs(state, catalog.outposts.definitions[state.kind])
    kit = None
    if state.level < min(level, catalog.outposts.maximum_level):
        kit = {
            r: scaled(a * 1000, state.level + 1, 155)
            for r, a in catalog.outposts.definitions[state.kind].cost.items()
        }
    return OutpostView(
        id=post.id,
        name=post.name,
        kind=cast(OutpostKind, post.kind),
        x=post.x,
        y=post.y,
        level=state.level,
        maximum_level=catalog.outposts.maximum_level,
        crew=state.crew,
        capacity_milli=capacity(state, catalog.outposts.definitions[state.kind]) // Q,
        stocks_milli={r: a // Q for r, a in state.stocks.items()},
        net_per_hour_milli={
            r: budget.net[r] * HOUR_US // ((budget.end_us - budget.start_us) * Q)
            for r in RESOURCE_IDS
        },
        protected_milli=protected,
        collectable_milli={r: max(0, state.stocks[r] // Q - protected.get(r, 0)) for r in produced},
        rations_permille=budget.rations_permille,
        heating_permille=budget.heating_permille,
        observed_us=state.time_us,
        catching_up=state.time_us < now_us,
        upgrade_cost_milli=kit,
        supply_resources=supply_resources(catalog, post),
        research_speed_permille=min(300, catalog.outposts.definitions[state.kind].research_speed_permille
                                      * state.level * budget.factor // 1_000_000_000),
        research_support_per_level_permille=catalog.outposts.definitions[state.kind].research_speed_permille,
    )


def history(db: Session, world: World, account_id: UUID) -> OutpostHistory:
    member(db, world.id, account_id)
    catalog = world_catalog(db, world)
    if catalog.outposts is None:
        raise HTTPException(409, "outposts_not_active")
    city = own_city(db, world.id, account_id)
    clock = world_clock(db, world)
    now = game_time(clock, datetime.now(UTC))
    event = next_event(db, world, catalog)
    boundary = event.due_us if event is not None and event.due_us <= now else None
    used, maximum = slots(db, city)
    rows = db.scalars(
        select(Outpost)
        .where(Outpost.world_id == world.id, Outpost.account_id == account_id)
        .order_by(Outpost.created_us, Outpost.id)
        .limit(10)
    )
    return OutpostHistory(
        posts=[
            view(world, catalog, post, now, clock.speed, command_level(db, city), boundary)
            for post in rows
        ],
        used_slots=used,
        maximum_slots=maximum,
    )
