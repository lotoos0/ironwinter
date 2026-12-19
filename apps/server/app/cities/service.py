from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import Balance, City, Ledger, Plot
from app.content import Catalog, scaled
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.engine import State
from app.economy.kernel import project_timeline, replan_city, replan_loaded_city, settle_timeline, settle_world
from app.economy.persistence import initialize_state, plots_for as plots_for
from app.economy.timeline import WorkOrder
from app.economy.views import survival_view
from app.simulation.clock import MICROSECOND, game_time
from app.simulation.models import Job, Outbox, ScheduledEvent
from app.worlds.models import Membership, World, WorldClock
from app.worlds.schemas import (
    CityView, CommandResult, ConstructionCommand, JobView, JoinWorld, PlotView, Quote,
)
from app.worlds.service import clock_view, member, world_catalog, world_view
from app.weather.engine import sample


def own_city(db: Session, world_id: UUID, account_id: UUID) -> City:
    city = db.scalar(select(City).where(City.world_id == world_id, City.account_id == account_id))
    if city is None:
        raise HTTPException(404, "city_not_found")
    return city


def world_clock(db: Session, world: World) -> WorldClock:
    clock = db.get(WorldClock, world.id)
    if clock is None:
        raise RuntimeError("World clock missing")
    return clock


def notify(db: Session, city: City, clock: WorldClock, kind: str, entity_id: UUID) -> None:
    db.add(Outbox(world_id=city.world_id, account_id=city.account_id, revision=clock.revision,
                  kind=kind, payload={"entity_id": str(entity_id)}, published=False))


def settle_jobs(db: Session, world: World, now: datetime, *, limit: int = 100) -> bool:
    """Caller holds world lock. State, event receipt and outbox commit atomically."""
    clock = world_clock(db, world)
    due = game_time(clock, now)
    catalog = world_catalog(db, world)
    if catalog.survival is not None:
        return settle_world(db, world, catalog, due, city_limit=limit)
    events = list(db.scalars(select(ScheduledEvent).where(
        ScheduledEvent.world_id == world.id, ScheduledEvent.done.is_(False),
        ScheduledEvent.due_us <= due,
    ).order_by(ScheduledEvent.due_us, ScheduledEvent.priority, ScheduledEvent.id).limit(limit + 1)))
    for event in events[:limit]:
        job = db.get(Job, event.job_id)
        if job is None or job.world_id != world.id:
            raise RuntimeError("Invalid scheduled job reference")
        if job.status == "active":
            plot = db.get(Plot, (world.id, job.city_id, job.plot_number))
            city = db.get(City, job.city_id)
            if plot is None or city is None or plot.building != job.building:
                raise RuntimeError("Invalid construction state")
            plot.level = job.target_level
            job.status = "completed"
            clock.revision += 1
            notify(db, city, clock, "construction_completed", job.id)
        event.done = True
    db.flush()
    return len(events) > limit


def quote(catalog: Catalog, building: str, level: int) -> Quote:
    definition = catalog.buildings[building]
    return Quote(building=building, target_level=level,
                 cost={key: scaled(value * catalog.quantity_scale, level, 155)
                       for key, value in definition.cost.items()},
                 duration_us=scaled(definition.seconds, level, 135) * MICROSECOND)


def repair_quote(catalog: Catalog, plot: Plot) -> Quote | None:
    if catalog.survival is None or plot.building is None or plot.level == 0 or plot.condition == 1000:
        return None
    basis = quote(catalog, plot.building, plot.level)
    missing = 1000 - plot.condition
    return Quote(building=plot.building, target_level=plot.level,
                 cost={resource: max(1, amount * missing // 4000) for resource, amount in basis.cost.items()},
                 duration_us=max(60 * MICROSECOND, basis.duration_us * missing // 1000))


def construction_capacity(catalog: Catalog, city: City, plots: list[Plot]) -> int:
    command_level = max((p.level for p in plots if p.building == "command_center"), default=1)
    if catalog.survival is not None:
        return command_level * catalog.construction.parallel_per_command_level
    operating_workers = sum(catalog.buildings[p.building].workforce for p in plots
                            if p.building is not None and p.level > 0)
    return max(0, min(command_level * catalog.construction.parallel_per_command_level,
                      (city.workforce - operating_workers) // catalog.construction.workers_per_job))


def building_quotes(catalog: Catalog, plots: list[Plot], plot: Plot,
                    researched: list[str] | None = None) -> list[Quote]:
    levels = dict.fromkeys(catalog.buildings, 0)
    for existing in plots:
        if existing.building is not None:
            levels[existing.building] = max(levels[existing.building], existing.level)
    if plot.number >= min(12, 6 + levels["command_center"] * 2):
        return []
    result = []
    for name, definition in catalog.buildings.items():
        if plot.building is not None and plot.building != name:
            continue
        if plot.level >= definition.max_level:
            continue
        if plot.building is None and definition.unique and any(p.building == name for p in plots):
            continue
        if any(levels[parent] < required for parent, required in definition.requires.items()):
            continue
        offer = quote(catalog, name, plot.level + 1)
        requirement = catalog.research.building_requirement(name) if catalog.research else None
        offer.research_requirement = requirement
        offer.research_unlocked = requirement is None or requirement in (researched or [])
        result.append(offer)
    return result


def legal_quotes(catalog: Catalog, plots: list[Plot], plot: Plot,
                 researched: list[str] | None = None) -> list[Quote]:
    return [offer for offer in building_quotes(catalog, plots, plot, researched) if offer.research_unlocked]


def join_world(db: Session, world: World, account_id: UUID, body: JoinWorld) -> CommandResult:
    if db.get(Membership, (world.id, account_id)):
        raise HTTPException(409, "already_joined")
    catalog = world_catalog(db, world)
    if body.faction not in catalog.factions:
        raise HTTPException(422, "invalid_faction")
    now = datetime.now(UTC)
    clock = world_clock(db, world)
    if catalog.npc is not None:
        from app.npc.timeline import settle_events
        if settle_events(db,world,catalog,game_time(clock,now)):
            raise HTTPException(409,"catchup_pending")
    if body.expected_revision is not None and body.expected_revision != clock.revision:
        raise HTTPException(409, "revision_conflict")
    db.add(Membership(world_id=world.id, account_id=account_id,
                      faction=body.faction, joined_at=now))
    db.flush()
    city = City(id=uuid4(), world_id=world.id, account_id=account_id, name=body.city_name.strip(),
                population=100, workforce=60)
    db.add(city)
    db.flush()
    if catalog.protection is not None:
        from app.diplomacy.protection import initialize as initialize_protection
        initialize_protection(db, world, city, catalog, clock, game_time(clock, now))
    for number in range(12):
        building = {0: "generator", 1: "command_center"}.get(number)
        db.add(Plot(world_id=world.id, city_id=city.id, number=number,
                    ring=1 if number < 4 else (2 if number < 8 else 3),
                    building=building, level=1 if building else 0))
    for resource, amount in catalog.starting_resources.items():
        db.add(Balance(world_id=world.id, city_id=city.id, resource=resource,
                       amount=amount * catalog.quantity_scale))
    db.flush()
    if catalog.survival is not None:
        city.region = sample(world.seed, city.id.hex, "city-region") % 64
        if catalog.exploration is not None:
            from app.exploration.service import place_city
            place_city(db, world, city, catalog.exploration, game_time(clock, now))
        if catalog.military is not None:
            from app.military.persistence import garrison
            garrison(db, city)
        initialize_state(db, world, city, catalog, game_time(clock, now))
        if catalog.npc is not None and catalog.npc.raids is not None:
            from app.npc.raid_service import watch_city
            watch_city(db,world,city,catalog,game_time(clock,now))
    for resource, amount in catalog.starting_resources.items():
        db.add(Ledger(world_id=world.id, city_id=city.id, resource=resource,
                      delta=amount * catalog.quantity_scale, reason="starter_grant",
                      correlation_id=city.id, game_us=game_time(clock, now)))
    clock.revision += 1
    notify(db, city, clock, "city_founded", city.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
                          result={"city_id": str(city.id)})


def start_construction(
    db: Session, world: World, account_id: UUID, body: ConstructionCommand,
) -> CommandResult:
    member(db, world.id, account_id)
    now = datetime.now(UTC)
    city = own_city(db, world.id, account_id)
    catalog = world_catalog(db, world)
    pending, settled, completed = _settle_command_state(db, world, city, catalog, now)
    if pending:
        raise HTTPException(409, "catchup_pending")
    clock = world_clock(db, world)
    if body.expected_revision is not None and body.expected_revision != clock.revision:
        raise HTTPException(409, "revision_conflict")
    plots = plots_for(db, city)
    plot = next(p for p in plots if p.number == body.plot)
    active = list(db.scalars(select(Job).where(Job.world_id == world.id, Job.city_id == city.id,
                                              Job.status == "active", Job.kind.in_(["construction", "repair", "rail", "rail_repair"]))))
    if any(job.plot_number == body.plot and job.kind in {'construction', 'repair'} for job in active):
        raise HTTPException(409, "plot_busy")
    if len(active) >= construction_capacity(catalog, city, plots):
        raise HTTPException(409, "construction_capacity")
    researched = settled.researched if settled is not None and catalog.research else []
    chosen = next((q for q in building_quotes(catalog, plots, plot, researched) if q.building == body.building), None)
    if chosen is None:
        raise HTTPException(409, "building_prerequisites")
    if not chosen.research_unlocked:
        raise HTTPException(409, "building_research_locked")
    balances = {b.resource: b for b in db.scalars(select(Balance).where(
        Balance.world_id == world.id, Balance.city_id == city.id))}
    if any(balances[resource].amount < amount for resource, amount in chosen.cost.items()):
        raise HTTPException(409, "insufficient_resources")
    job_id = uuid4()
    started = game_time(clock, now)
    for resource, amount in chosen.cost.items():
        balances[resource].amount -= amount
        db.add(Ledger(world_id=world.id, city_id=city.id, resource=resource, delta=-amount,
                      reason="construction_reservation", correlation_id=job_id, game_us=started))
    plot.building = chosen.building
    job = Job(id=job_id, world_id=world.id, city_id=city.id, plot_number=plot.number,
               building=chosen.building, target_level=chosen.target_level, status="active",
               started_us=started, due_us=started + chosen.duration_us, cost=chosen.cost,
               remaining_work_us=chosen.duration_us if catalog.survival else None)
    db.add(job)
    db.flush()
    db.add(ScheduledEvent(world_id=world.id, job_id=job_id, due_us=job.due_us, priority=0, done=False))
    db.flush()
    if settled is not None:
        if completed:
            # Completions can change derived military and commander effects.
            replan_city(db, world, city, catalog)
        else:
            # Reservation changes stocks and crew demand only. A new level-zero
            # plot has no production until completion. Preserve fractional stock.
            settled.stocks = {r: b.amount * Q + b.residual for r, b in balances.items()}
            settled.construction_jobs = len(active) + 1
            replan_loaded_city(db, world, city, catalog, settled)
    clock.revision += 1
    notify(db, city, clock, "construction_started", job_id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
                          result={"job_id": str(job_id), "due_us": job.due_us})


def cancel_construction(
    db: Session, world: World, account_id: UUID, job_id: UUID, expected_revision: int | None,
) -> CommandResult:
    city = own_city(db, world.id, account_id)
    now = datetime.now(UTC)
    catalog = world_catalog(db, world)
    if settle_command(db, world, city, catalog, now):
        raise HTTPException(409, "catchup_pending")
    clock = world_clock(db, world)
    if expected_revision is not None and expected_revision != clock.revision:
        raise HTTPException(409, "revision_conflict")
    job = db.get(Job, job_id)
    if job is None or job.world_id != world.id or job.city_id != city.id:
        raise HTTPException(404, "job_not_found")
    if job.status != "active":
        raise HTTPException(409, "job_not_active")
    capacity = catalog.base_capacity * catalog.quantity_scale
    if catalog.survival is not None:
        state, _ = settle_timeline(db, world, city, catalog, game_time(clock, now))
        assert state.plan is not None
        capacity = state.plan.capacities["coal"] // Q
    refunds = {}
    for resource, amount in job.cost.items():
        balance = db.get(Balance, (world.id, city.id, resource))
        assert balance is not None
        refund = min(amount * catalog.construction.cancel_refund_percent // 100,
                     max(0, (capacity * Q - state.total(resource)) // Q)
                     if catalog.survival is not None else max(0, capacity - balance.amount))
        balance.amount += refund
        refunds[resource] = refund
        db.add(Ledger(world_id=world.id, city_id=city.id, resource=resource, delta=refund,
                      reason={"recruitment": "recruitment_refund", "research": "research_refund", "rail": "rail_work_refund", "rail_repair": "rail_work_refund"}.get(job.kind, "construction_refund"), correlation_id=job_id,
                      game_us=game_time(clock, now)))
    plot = db.get(Plot, (world.id, city.id, job.plot_number))
    assert plot is not None
    if plot.level == 0:
        plot.building = None
    if job.kind in {'rail', 'rail_repair'}:
        from app.logistics.work import cancel as cancel_rail
        cancel_rail(db, world, city, job)
    job.status = "cancelled"
    for event in db.scalars(select(ScheduledEvent).where(ScheduledEvent.world_id == world.id,
                                                        ScheduledEvent.job_id == job_id)):
        event.done = True
    db.flush()
    if catalog.survival is not None:
        replan_city(db, world, city, catalog)
    clock.revision += 1
    notify(db, city, clock, {"recruitment": "recruitment_cancelled", "research": "research_cancelled", "rail": "rail_cancelled", "rail_repair": "rail_cancelled"}.get(job.kind, "construction_cancelled"), job_id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
                          result={"job_id": str(job_id), "refund": refunds})


def settle_command(db: Session, world: World, city: City, catalog: Catalog, now: datetime) -> bool:
    pending, _, _ = _settle_command_state(db, world, city, catalog, now)
    return pending


def _settle_command_state(db: Session, world: World, city: City, catalog: Catalog,
                          now: datetime) -> tuple[bool, State | None, bool]:
    if catalog.survival is None:
        return settle_jobs(db, world, now), None, False
    target = game_time(world_clock(db, world), now)
    state, trace = settle_timeline(db, world, city, catalog, target)
    return state.time_us < target or trace.pending_events, state, bool(trace.completed)


def city_view(db: Session, world: World, account_id: UUID, catalog: Catalog) -> CityView:
    membership = member(db, world.id, account_id)
    now = datetime.now(UTC)
    city = own_city(db, world.id, account_id)
    clock = world_clock(db, world)
    projected = None
    projected_orders = {}
    if catalog.survival is not None:
        plots = plots_for(db, city)
        projected, orders, trace = project_timeline(db, world, city, catalog, game_time(clock, now), plots=plots)
        projected_orders = {order.identifier: order for order in orders}
        catching_up = projected.time_us < game_time(clock, now) or trace.pending_events
    else:
        catching_up = settle_jobs(db, world, now)
        plots = plots_for(db, city)
    if projected is not None:
        # Transient view rows keep projection completely separate from ORM state.
        buildings = {building.number: building for building in projected.buildings}
        plots = [Plot(world_id=p.world_id, city_id=p.city_id, number=p.number, ring=p.ring,
                      building=p.building, level=buildings[p.number].level if p.number in buildings else p.level,
                      condition=buildings[p.number].condition if p.number in buildings else p.condition)
                 for p in plots]
    command_level = max(p.level for p in plots if p.building == "command_center")
    jobs = list(db.scalars(select(Job).where(Job.world_id == world.id, Job.city_id == city.id, Job.kind.in_(["construction", "repair"]))
                            .order_by((Job.status == "active").desc(), Job.started_us.desc(), Job.id)
                            .limit(50)))
    unlocked_count = min(12, 6 + command_level * 2)
    researched = projected.researched if projected else []
    empty_quotes: list[Quote] | None = None

    def offers(plot: Plot) -> list[Quote]:
        nonlocal empty_quotes
        if plot.number >= unlocked_count:
            return []
        if plot.building is not None or plot.level != 0:
            return building_quotes(catalog, plots, plot, researched)
        # All unlocked vacant plots share the same prerequisites and prices.
        if empty_quotes is None:
            empty_quotes = building_quotes(catalog, plots, plot, researched)
        return empty_quotes

    response = CityView(
        id=city.id, name=city.name, world=world_view(world, True, clock.speed), clock=clock_view(clock, now),
        faction=membership.faction, population=projected.population if projected else city.population,
        faction_effects=catalog.faction_profile(membership.faction) if catalog.faction_rules else None,
        workforce=(max(0, projected.population * catalog.survival.workforce_percent // 100 - projected.mobilized)
                   if projected and catalog.survival else city.workforce),
        research_available=catalog.research is not None,
        commanders_available=catalog.commanders is not None,
        market_available=catalog.market is not None,
        rail_available=catalog.rail is not None,
        field_supply_available=catalog.field_supply is not None,
        field_supply_rules=catalog.field_supply,
        diplomacy_available=catalog.diplomacy is not None,
        diplomacy_rules=catalog.diplomacy,
        city_combat_available=catalog.city_combat is not None,
        city_combat_rules=catalog.city_combat,
        interception_available=catalog.interception is not None,
        interception_rules=catalog.interception,
        reinforcement_available=catalog.reinforcement is not None,
        escort_available=catalog.escort is not None,
        alliance_available=catalog.alliance is not None,
        reinforcement_rules=catalog.reinforcement,
        commander_capture_available=catalog.commander_capture is not None,
        commander_capture_rules=catalog.commander_capture,
        construction_workers=(projected.plan.workers["construction"] if projected and projected.plan else
                              sum(j.status == "active" for j in jobs) * catalog.construction.workers_per_job),
        construction_capacity=construction_capacity(catalog, city, plots),
        quantity_scale=catalog.quantity_scale,
        capacity=projected.plan.capacities["coal"] // Q if projected and projected.plan else catalog.base_capacity * catalog.quantity_scale,
        cancel_refund_percent=catalog.construction.cancel_refund_percent,
        balances=({r: amount // Q for r, amount in projected.stocks.items()} if projected else
                  {b.resource: b.amount for b in db.scalars(select(Balance).where(
                      Balance.world_id == world.id, Balance.city_id == city.id).order_by(Balance.resource))}),
        plots=[PlotView(number=p.number, ring=p.ring, building=p.building, level=p.level,
                         unlocked=p.number < unlocked_count,
                         quotes=offers(p), condition=p.condition,
                         temperature_centi=projected.plan.temperatures.get(p.number) if projected and projected.plan else None,
                         workers=projected.plan.workers.get(str(p.number), 0) if projected and projected.plan else 0,
                         repair_quote=repair_quote(catalog, p))
               for p in plots],
        jobs=[job_view(j, projected_orders.get(str(j.id)), projected.time_us if projected else None)
              for j in jobs], catching_up=catching_up,
        survival=survival_view(projected, catalog) if projected else None,
        military_available=catalog.military is not None,
        exploration_available=catalog.exploration is not None,
        outposts_available=catalog.outposts is not None,
    )
    db.commit()
    return response


def job_view(job: Job, order: WorkOrder | None, projected_us: int | None) -> JobView:
    completed = order is not None and order.completed_us is not None
    due = job.due_us
    if order is not None:
        if order.completed_us is not None:
            due = order.completed_us
        elif projected_us is not None:
            due = projected_us + order.remaining_work_us
    return JobView(id=job.id, plot=job.plot_number, building=job.building, target_level=job.target_level,
                   started_us=job.started_us, due_us=due, status="completed" if completed else job.status,
                   cost=job.cost, kind=job.kind, remaining_work_us=order.remaining_work_us if order else job.remaining_work_us,
                   paused_reason=order.paused_reason if order else job.paused_reason)
