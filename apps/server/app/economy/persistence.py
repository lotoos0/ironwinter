"""Transactional economy checkpoints. Callers hold the world's mutation lock."""
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import Balance, City, Ledger, Plot
from app.content import Catalog, SECTORS
from app.economy.engine import (
    Building, INVENTORY_DENOMINATOR, State, Trace, advance,
)
from app.economy.models import EconomyCheckpoint, WorkforcePriority
from app.economy.snapshot import export_snapshot, restore_snapshot
from app.simulation.models import Job
from app.worlds.models import Membership, World, WorldClock


def balances_for(db: Session, city: City) -> dict[str, Balance]:
    return {b.resource: b for b in db.scalars(select(Balance).where(
        Balance.world_id == city.world_id, Balance.city_id == city.id).order_by(Balance.resource))}


def plots_for(db: Session, city: City) -> list[Plot]:
    return list(db.scalars(select(Plot).where(Plot.world_id == city.world_id, Plot.city_id == city.id)
                           .order_by(Plot.number)))


def building_states(plots: list[Plot]) -> list[Building]:
    return [Building(p.number, p.building, p.level, p.ring, p.condition, p.condition_accumulator, p.combat_residual)
            for p in plots if p.building is not None and p.level > 0]


def load_state(db: Session, world: World, city: City, catalog: Catalog, *,
               plots: list[Plot] | None = None) -> State:
    checkpoint = db.get(EconomyCheckpoint, (world.id, city.id))
    if checkpoint is None or city.world_id != world.id or checkpoint.catalog_id != world.catalog_id:
        raise RuntimeError("Missing or mismatched economy checkpoint")
    # Authoritative tables supply mutable resources/population/buildings. They are
    # deliberately excluded from the JSON checkpoint to avoid two sources of truth.
    # Only replace top-level fields. The snapshot decoder creates independent
    # nested objects via JSON before simulation mutates any state.
    payload = checkpoint.payload.copy()
    data = payload["state"] = payload["state"].copy()
    data["stocks"] = {resource: balance.amount * INVENTORY_DENOMINATOR + balance.residual
                      for resource, balance in balances_for(db, city).items()}
    if plots is None:
        plots = plots_for(db, city)
    elif any(p.world_id != world.id or p.city_id != city.id for p in plots):
        raise RuntimeError("Mismatched city plots")
    data["buildings"] = [vars(building) for building in building_states(plots)]
    data["population"] = city.population
    data["region"] = city.region
    membership = db.get(Membership, (world.id, city.account_id))
    assert membership is not None
    data["faction"] = membership.faction if catalog.faction_rules else None
    data["priorities"] = list(db.scalars(select(WorkforcePriority.sector).where(
        WorkforcePriority.world_id == world.id, WorkforcePriority.city_id == city.id,
    ).order_by(WorkforcePriority.priority)))
    data["construction_jobs"] = db.scalar(select(func.count()).select_from(Job).where(
        Job.world_id == world.id, Job.city_id == city.id, Job.status == "active", Job.kind.in_(["construction", "repair", "rail", "rail_repair"]))) or 0
    if catalog.research is not None:
        data["researched"] = list(db.scalars(select(Job.technology).where(
            Job.world_id == world.id, Job.city_id == city.id, Job.kind == "research",
            Job.status == "completed").order_by(Job.technology)))
    if catalog.military is not None:
        from app.military.persistence import totals
        military = totals(db, city, catalog)
        data["mobilized"] = military.mobilized
        data["training_workers"] = military.training_workers
        data["military_food_per_hour"] = military.food_per_hour
        data["military_fuel_per_hour"] = military.fuel_per_hour
    state = restore_snapshot(payload, catalog)
    clock = db.get(WorldClock, world.id)
    if state.time_us != checkpoint.settled_us or state.seed != world.seed or clock is None or state.speed != clock.speed:
        raise RuntimeError("Invalid checkpoint clock/seed")
    if catalog.commanders is not None:
        from app.commanders.civic import attach as attach_commanders
        attach_commanders(db, world, city, catalog, state)
    from app.research.support import enabled
    if enabled(catalog):
        from app.research.support_persistence import attach
        attach(db, world, city, catalog, state)
    return state


def save_state(db: Session, world: World, city: City, catalog: Catalog, state: State,
               trace: Trace, correlation_id: UUID | None = None) -> None:
    if city.world_id != world.id or state.seed != world.seed or catalog.survival is None:
        raise RuntimeError("Cross-world economy write rejected")
    payload = export_snapshot(state, catalog)
    if payload["catalog_id"] != world.catalog_id:
        raise RuntimeError("Cross-world economy write rejected")
    balances = balances_for(db, city)
    for resource, quantity in state.stocks.items():
        balances[resource].amount, balances[resource].residual = divmod(quantity, INVENTORY_DENOMINATOR)
    by_number = {p.number: p for p in plots_for(db, city)}
    for building in state.buildings:
        if (building.number not in by_number or by_number[building.number].building != building.kind
                or by_number[building.number].level != building.level):
            raise RuntimeError("Economy building snapshot disagrees with authoritative plots")
        by_number[building.number].condition = building.condition
        by_number[building.number].condition_accumulator = building.condition_accumulator
        by_number[building.number].combat_residual = building.combat_residual
    city.population, city.region = state.population, state.region
    city.workforce = max(0, state.population * catalog.survival.workforce_percent // 100 - state.mobilized)
    for derived in ("stocks", "buildings", "population", "region", "priorities", "construction_jobs", "faction", "research_support_permille", "commander_industry_permille", "commander_research_permille"):
        payload["state"].pop(derived)
    if catalog.research is not None:
        payload["state"].pop("researched")
    if catalog.military is not None:
        for derived in ("mobilized", "training_workers", "military_food_per_hour", "military_fuel_per_hour"):
            payload["state"].pop(derived)
    checkpoint = db.get(EconomyCheckpoint, (world.id, city.id))
    if checkpoint is None:
        checkpoint = EconomyCheckpoint(world_id=world.id, city_id=city.id, catalog_id=world.catalog_id,
                                        settled_us=state.time_us, payload=payload)
        db.add(checkpoint)
    else:
        checkpoint.settled_us = state.time_us
        # Replace the JSON structure; ORM JSONB does not track nested in-place edits.
        checkpoint.payload = payload
    correlation = correlation_id or uuid4()
    for (reason, resource), delta in trace.ledger.items():
        if delta:
            db.add(Ledger(world_id=world.id, city_id=city.id, resource=resource, delta=delta,
                          reason=reason, correlation_id=correlation, game_us=state.time_us))
    db.flush()


def initialize_state(db: Session, world: World, city: City, catalog: Catalog, game_us: int) -> State:
    if catalog.survival is None or db.get(EconomyCheckpoint, (world.id, city.id)) is not None:
        raise RuntimeError("Invalid economy initialization")
    clock = db.get(WorldClock, world.id)
    assert clock is not None
    membership = db.get(Membership, (world.id, city.account_id))
    assert membership is not None
    for priority, sector in enumerate(SECTORS):
        db.add(WorkforcePriority(world_id=world.id, city_id=city.id, sector=sector, priority=priority))
    state = State(game_us,
                  {resource: balance.amount * INVENTORY_DENOMINATOR + balance.residual
                   for resource, balance in balances_for(db, city).items()},
                  building_states(plots_for(db, city)), world.seed, city.region, speed=clock.speed,
                  population=city.population, reserve_hours=catalog.survival.reserve_real_hours,
                  faction=membership.faction if catalog.faction_rules else None)
    trace = advance(state, catalog, game_us)
    save_state(db, world, city, catalog, state, trace)
    return state


def settle_city(db: Session, world: World, city: City, catalog: Catalog, target_us: int,
                *, max_segments: int = 128) -> tuple[State, Trace]:
    state = load_state(db, world, city, catalog)
    trace = advance(state, catalog, target_us, max_segments=max_segments)
    save_state(db, world, city, catalog, state, trace)
    return state, trace


def project_city(db: Session, world: World, city: City, catalog: Catalog, target_us: int,
                 *, max_segments: int = 128) -> tuple[State, Trace]:
    state = load_state(db, world, city, catalog)
    return state, advance(state, catalog, target_us, max_segments=max_segments)
