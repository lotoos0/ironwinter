"""Validated military commands; API/worker share the authoritative city timeline."""
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import Balance, City, Ledger, Plot
from app.cities.service import notify, own_city, settle_command, world_clock
from app.content import Catalog
from app.combat.rules import ROLES
from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q, ceil_div
from app.economy.kernel import project_timeline, replan_city
from app.economy.persistence import load_state
from app.military.models import Army, UnitLedger, UnitStack
from app.military.schemas import (
    ArmyView, CreateArmy, DemobilizeUnits, MilitaryView, RecruitCommand, RecruitOption, StackView,
    TrainingView, TransferUnits,
)
from app.simulation.clock import MICROSECOND, game_time
from app.weather.engine import HOUR_US
from app.simulation.models import Job, ScheduledEvent
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, member, world_catalog

ARMY_LIMIT = 16


def city_catalog(db: Session, world: World, account_id: UUID) -> tuple[City, Catalog]:
    member(db, world.id, account_id)
    city, catalog = own_city(db, world.id, account_id), world_catalog(db, world)
    if catalog.military is None:
        raise HTTPException(409, "military_not_active")
    return city, catalog


def prepare(db: Session, world: World, account_id: UUID, body: Command) -> tuple[City, Catalog, datetime]:
    city, catalog = city_catalog(db, world, account_id)
    now = datetime.now(UTC)
    if settle_command(db, world, city, catalog, now):
        raise HTTPException(409, "catchup_pending")
    clock = world_clock(db, world)
    if body.expected_revision is not None and body.expected_revision != clock.revision:
        raise HTTPException(409, "revision_conflict")
    return city, catalog, now


def recruit(db: Session, world: World, account_id: UUID, body: RecruitCommand) -> CommandResult:
    city, catalog, now = prepare(db, world, account_id, body)
    assert catalog.military is not None and catalog.survival is not None
    unit = catalog.military.units.get(body.unit)
    if unit is None:
        raise HTTPException(422, "invalid_unit")
    if catalog.research is not None:
        required = catalog.research.unit_requirement(body.unit)
        if required is not None and required not in load_state(db, world, city, catalog).researched:
            raise HTTPException(409, "unit_research_locked")
    membership = member(db, world.id, account_id)
    if unit.faction is not None and unit.faction != membership.faction:
        raise HTTPException(403, "unit_faction_locked")
    plots = list(db.scalars(select(Plot).where(Plot.world_id == world.id, Plot.city_id == city.id)))
    plot = next(p for p in plots if p.number == body.plot)
    levels = {name: max((p.level for p in plots if p.building == name), default=0) for name in catalog.buildings}
    if plot.building != unit.facility or plot.level < unit.requires[unit.facility] or any(
            levels[name] < level for name, level in unit.requires.items()):
        raise HTTPException(409, "recruitment_prerequisites")
    if db.scalar(select(Job.id).where(Job.world_id == world.id, Job.city_id == city.id,
                                     Job.plot_number == body.plot, Job.status == "active", Job.kind == "recruitment")):
        raise HTTPException(409, "training_capacity")
    manpower = body.count * unit.manpower
    if manpower > city.workforce or manpower > city.population - catalog.survival.minimum_population:
        raise HTTPException(409, "insufficient_manpower")
    cost = {resource: catalog.faction_profile(membership.faction).unit_cost(amount * catalog.quantity_scale) * body.count for resource, amount in unit.cost.items()}
    balances = {resource: db.get(Balance, (world.id, city.id, resource)) for resource in cost}
    if any(balance is None or balance.amount < cost[resource] for resource, balance in balances.items()):
        raise HTTPException(409, "insufficient_resources")
    clock = world_clock(db, world)
    started, job_id = game_time(clock, now), uuid4()
    duration = ceil_div(unit.seconds * body.count * MICROSECOND, plot.level)
    for resource, amount in cost.items():
        balance = balances[resource]
        assert balance is not None
        balance.amount -= amount
        db.add(Ledger(world_id=world.id, city_id=city.id, resource=resource, delta=-amount,
                      reason="recruitment_reservation", correlation_id=job_id, game_us=started))
    job = Job(id=job_id, world_id=world.id, city_id=city.id, plot_number=body.plot, building=unit.facility,
               target_level=plot.level, status="active", started_us=started, due_us=started + duration,
               cost=cost, kind="recruitment", remaining_work_us=duration, unit=body.unit,
               unit_count=body.count, reserved_manpower=manpower)
    db.add(job)
    db.flush()
    event = ScheduledEvent(world_id=world.id, job_id=job_id, due_us=job.due_us, priority=0, done=False)
    db.add(event)
    db.flush()
    state = replan_city(db, world, city, catalog)
    assert state.plan is not None
    if state.plan.workers.get("training:" + str(job_id), 0) < unit.training_workers:
        raise HTTPException(409, "training_workforce")
    factor = state.plan.operating_factors.get(body.plot, 0)
    if factor == 0:
        raise HTTPException(409, "training_facility_unavailable")
    job.due_us = min(state.plan.end_us, started + ceil_div(duration * FACTOR, factor))
    event.due_us = min(job.due_us, state.plan.end_us)
    clock.revision += 1
    notify(db, city, clock, "recruitment_started", job_id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
                          result={"job_id": str(job_id), "due_us": job.due_us, "manpower": manpower, "cost": cost})


def own_army(db: Session, city: City, army_id: UUID) -> Army:
    army = db.get(Army, army_id)
    if army is None or army.world_id != city.world_id or army.city_id != city.id or army.account_id != city.account_id:
        raise HTTPException(404, "army_not_found")
    if army.status != "stationed":
        raise HTTPException(409, "army_not_stationed")
    return army


def create_army(db: Session, world: World, account_id: UUID, body: CreateArmy) -> CommandResult:
    city, _, now = prepare(db, world, account_id, body)
    count = db.scalar(select(func.count()).select_from(Army).where(
        Army.world_id == world.id, Army.city_id == city.id, Army.kind == "field")) or 0
    if count >= ARMY_LIMIT:
        raise HTTPException(409, "army_limit")
    army = Army(id=uuid4(), world_id=world.id, city_id=city.id, account_id=account_id,
                 name=body.name, kind="field", status="stationed")
    db.add(army)
    clock = world_clock(db, world)
    clock.revision += 1
    notify(db, city, clock, "army_created", army.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={"army_id": str(army.id)})


def transfer(db: Session, world: World, account_id: UUID, key: UUID, body: TransferUnits) -> CommandResult:
    city, catalog, now = prepare(db, world, account_id, body)
    assert catalog.military is not None
    source, target = own_army(db, city, body.source_id), own_army(db, city, body.target_id)
    if source.id == target.id:
        raise HTTPException(422, "same_army")
    definition = catalog.military.units.get(body.unit)
    stack = db.get(UnitStack, (world.id, source.id, body.unit))
    if definition is None or stack is None or stack.count < body.count:
        raise HTTPException(409, "insufficient_units")
    destination = db.get(UnitStack, (world.id, target.id, body.unit))
    if destination is None:
        destination = UnitStack(world_id=world.id, army_id=target.id, unit=body.unit, count=0, wound_milli=0)
        db.add(destination)
    wound = stack.wound_milli if body.count == stack.count else 0
    if destination.wound_milli + wound >= definition.hp * 1000:
        raise HTTPException(409, "wounded_stack_conflict")
    if destination.count + body.count > 1000000:
        raise HTTPException(409, "unit_stack_limit")
    stack.count -= body.count
    stack.wound_milli -= wound
    destination.count += body.count
    destination.wound_milli += wound
    db.flush()
    clock = world_clock(db, world)
    for army_id, delta in ((source.id, -body.count), (target.id, body.count)):
        db.add(UnitLedger(world_id=world.id, army_id=army_id, unit=body.unit, delta=delta,
                           reason="army_transfer", correlation_id=key, game_us=game_time(clock, now)))
    clock.revision += 1
    notify(db, city, clock, "army_units_transferred", target.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={"army_id": str(target.id)})


def demobilize(db: Session, world: World, account_id: UUID, key: UUID, body: DemobilizeUnits) -> CommandResult:
    city, catalog, now = prepare(db, world, account_id, body)
    army = own_army(db, city, body.army_id)
    stack = db.get(UnitStack, (world.id, army.id, body.unit))
    if stack is None or stack.count < body.count:
        raise HTTPException(409, "insufficient_units")
    stack.count -= body.count
    if stack.count == 0:
        stack.wound_milli = 0
    clock = world_clock(db, world)
    db.add(UnitLedger(world_id=world.id, army_id=army.id, unit=body.unit, delta=-body.count,
                       reason="demobilization", correlation_id=key, game_us=game_time(clock, now)))
    db.flush()
    replan_city(db, world, city, catalog)
    clock.revision += 1
    notify(db, city, clock, "units_demobilized", army.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={"army_id": str(army.id)})


def overview(db: Session, world: World, account_id: UUID) -> MilitaryView:
    city, catalog = city_catalog(db, world, account_id)
    assert catalog.military is not None and catalog.survival is not None
    now, clock = datetime.now(UTC), world_clock(db, world)
    state, orders, trace = project_timeline(db, world, city, catalog, game_time(clock, now))
    assert state.plan is not None
    armies = list(db.scalars(select(Army).where(Army.world_id == world.id, Army.city_id == city.id).order_by(Army.kind, Army.id)))
    garrison = next((army for army in armies if army.kind == "garrison"), None)
    if garrison is None:
        raise RuntimeError("Military city has no garrison")
    views = {}
    for army in armies:
        views[army.id] = {stack.unit: StackView(unit=stack.unit, count=stack.count, wound_milli=stack.wound_milli)
                          for stack in db.scalars(select(UnitStack).where(
                              UnitStack.world_id == world.id, UnitStack.army_id == army.id)) if stack.count}
    for finished_order in orders:
        if finished_order.kind == "recruitment" and finished_order.completed_us is not None and finished_order.unit:
            stack = views[garrison.id].setdefault(finished_order.unit, StackView(unit=finished_order.unit, count=0, wound_milli=0))
            stack.count += finished_order.count
    projected = {order.identifier: order for order in orders}
    jobs = list(db.scalars(select(Job).where(Job.world_id == world.id, Job.city_id == city.id, Job.kind == "recruitment")
                            .order_by((Job.status == "active").desc(), Job.started_us.desc(), Job.id).limit(50)))
    training = []
    for job in jobs:
        order = projected.get(str(job.id))
        assert job.unit is not None and job.remaining_work_us is not None
        completed = order is not None and order.completed_us is not None
        factor = state.plan.operating_factors.get(job.plot_number, FACTOR)
        remaining = order.remaining_work_us if order else job.remaining_work_us
        residual = order.work_residual if order else job.work_residual
        due: int | None = job.due_us
        if order is not None:
            if order.completed_us is not None:
                due = order.completed_us
            elif order.paused_reason or factor == 0:
                due = None
            else:
                estimate = ceil_div(remaining * FACTOR - residual, factor)
                due = state.time_us + estimate if estimate <= 365 * 24 * HOUR_US else None
        training.append(TrainingView(id=job.id, plot=job.plot_number, unit=job.unit, count=job.unit_count,
                                     status="completed" if completed else job.status, started_us=job.started_us,
                                     due_us=due, remaining_work_us=remaining,
                                     paused_reason=order.paused_reason if order else job.paused_reason, cost=job.cost))
    faction = member(db, world.id, account_id).faction
    levels = {name: max((b.level for b in state.buildings if b.kind == name), default=0) for name in catalog.buildings}
    busy = {order.plot for order in orders if order.kind == "recruitment" and order.completed_us is None}
    options = [RecruitOption(unit=name, definition=unit,
                            unit_cost={r: catalog.faction_profile(faction).unit_cost(v * catalog.quantity_scale) for r, v in unit.cost.items()},
                            research_requirement=catalog.research.unit_requirement(name) if catalog.research else None,
                            research_unlocked=(catalog.research is None or catalog.research.unit_requirement(name) is None
                                               or catalog.research.unit_requirement(name) in state.researched),
                            faction_unlocked=unit.faction is None or unit.faction == faction,
                            eligible_plots=[b.number for b in state.buildings if b.kind == unit.facility and b.number not in busy
                                            and all(levels[parent] >= level for parent, level in unit.requires.items())])
               for name, unit in sorted(catalog.military.units.items(), key=lambda item: (item[1].tier, ROLES.index(item[1].role), item[0]))]
    return MilitaryView(city_id=city.id, clock=clock_view(clock, now), simulated_us=state.time_us,
                         mobilized=state.mobilized, available_manpower=max(0, state.population * catalog.survival.workforce_percent // 100 - state.mobilized),
                         supply_permille=state.plan.military_supply_permille, food_per_hour=state.military_food_per_hour,
                         fuel_per_hour=state.military_fuel_per_hour, quantity_scale=catalog.quantity_scale,
                         balances={r: amount // Q for r, amount in state.stocks.items()},
                         armies=[ArmyView(id=army.id, name=army.name, kind=army.kind, status=army.status,
                                          units=sorted(views[army.id].values(), key=lambda stack: stack.unit)) for army in armies],
                         training=training, catalog=options, catching_up=state.time_us < game_time(clock, now) or trace.pending_events, army_limit=ARMY_LIMIT)
