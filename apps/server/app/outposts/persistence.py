"""Transactional remote economy; callers hold the same world lock as missions."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.content import Catalog, RESOURCE_IDS
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.geography import region
from app.outposts.engine import State, advance
from app.outposts.models import Outpost, OutpostLedger
from app.outposts.snapshot import decode, encode
from app.weather.engine import HOUR_US
from app.worlds.models import World


def load(world: World, catalog: Catalog, outpost: Outpost) -> State:
    if (
        outpost.world_id != world.id
        or outpost.catalog_id != world.catalog_id
        or catalog.outposts is None
        or catalog.survival is None
    ):
        raise RuntimeError("Mismatched remote economy rules/world")
    if (outpost.region != region((outpost.x, outpost.y))
            or outpost.level > catalog.outposts.maximum_level
            or outpost.crew > catalog.outposts.crew):
        raise RuntimeError("Invalid remote settlement geography/crew/level")
    state = State(
        world.seed,
        outpost.region,
        outpost.settled_us,
        outpost.kind,
        outpost.deposit,
        outpost.level,
        outpost.crew,
        dict(outpost.stocks),
        decode(outpost.budget),
    )
    # Validation also runs when no time is due; corrupted checkpoints never bypass it.
    advance(
        state,
        catalog.outposts.definitions[state.kind],
        catalog.survival.food_per_person_hour,
        state.time_us,
    )
    return state


def save(db: Session, outpost: Outpost, state: State, *, reason: str, correlation_id: UUID) -> None:
    if (
        state.time_us < outpost.settled_us
        or state.kind != outpost.kind
        or state.deposit != outpost.deposit
        or state.region != outpost.region
    ):
        raise RuntimeError("Invalid remote economy checkpoint identity/time")
    for resource in RESOURCE_IDS:
        delta = state.stocks[resource] // Q - outpost.stocks[resource] // Q
        if delta:
            db.add(
                OutpostLedger(
                    world_id=outpost.world_id,
                    outpost_id=outpost.id,
                    resource=resource,
                    delta=delta,
                    reason=reason,
                    correlation_id=correlation_id,
                    game_us=state.time_us,
                )
            )
    outpost.settled_us = state.time_us
    outpost.stocks = dict(state.stocks)
    outpost.budget = encode(state.plan)
    outpost.level, outpost.crew = state.level, state.crew


def settle(
    db: Session,
    world: World,
    catalog: Catalog,
    outpost: Outpost,
    target_us: int,
    *,
    max_segments: int = 128,
) -> bool:
    from app.research.support import enabled
    if outpost.kind == "research" and enabled(catalog):
        from app.economy.models import EconomyCheckpoint
        checkpoint = db.get(EconomyCheckpoint, (world.id, outpost.city_id))
        if checkpoint is None or target_us > checkpoint.settled_us:
            raise RuntimeError("Research outpost must advance with its owning city")
    state = load(world, catalog, outpost)
    assert catalog.outposts is not None and catalog.survival is not None
    pending = advance(
        state,
        catalog.outposts.definitions[state.kind],
        catalog.survival.food_per_person_hour,
        target_us,
        max_segments=max_segments,
    )
    save(db, outpost, state, reason="operations", correlation_id=outpost.id)
    db.flush()
    return pending


def settle_remote_world(
    db: Session,
    world: World,
    catalog: Catalog,
    target_us: int,
    *,
    checkpoint_only: bool,
    limit: int,
    max_segments: int,
) -> bool:
    if catalog.outposts is None:
        return False
    if limit < 1:
        raise ValueError("Invalid remote catch-up budget")
    target = target_us // HOUR_US * HOUR_US if checkpoint_only else target_us
    from app.research.support import enabled
    query = select(Outpost).where(Outpost.world_id == world.id, Outpost.settled_us < target)
    if enabled(catalog):
        query = query.where(Outpost.kind != "research")
    rows = list(
        db.scalars(
            query
            .order_by(Outpost.settled_us, Outpost.id)
            .limit(limit + 1)
        )
    )
    pending = len(rows) > limit
    for outpost in rows[:limit]:
        pending |= settle(db, world, catalog, outpost, target, max_segments=max_segments)
    return pending
