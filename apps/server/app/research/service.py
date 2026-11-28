"""Owner-only research commands and read projections; callers hold the world lock."""
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import Balance, Ledger
from app.cities.service import notify, own_city, settle_command, world_clock
from app.content import RESOURCE_IDS
from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q, ceil_div
from app.economy.kernel import project_timeline, replan_city
from app.economy.persistence import load_state
from app.economy.timeline import research_factor, research_speed_bonus
from app.research.support import enabled as support_enabled
from app.research.rules import MODIFIER_CAPS
from app.research.schemas import ResearchJob, ResearchOption, ResearchView, StartResearch
from app.simulation.clock import MICROSECOND, game_time
from app.simulation.models import Job, ScheduledEvent
from app.weather.engine import HOUR_US
from app.worlds.models import World
from app.worlds.schemas import CommandResult
from app.worlds.service import clock_view, member, world_catalog


def start(db: Session, world: World, account_id: UUID, body: StartResearch) -> CommandResult:
    membership = member(db, world.id, account_id)
    city, catalog = own_city(db, world.id, account_id), world_catalog(db, world)
    if catalog.research is None:
        raise HTTPException(409, "research_not_active")
    rules = catalog.research
    node = rules.technologies.get(body.technology)
    if node is None:
        raise HTTPException(422, "invalid_technology")
    if node.faction is not None and node.faction != membership.faction:
        raise HTTPException(403, "technology_faction_locked")
    now, clock = datetime.now(UTC), world_clock(db, world)
    if settle_command(db, world, city, catalog, now):
        raise HTTPException(409, "catchup_pending")
    if body.expected_revision is not None and body.expected_revision != clock.revision:
        raise HTTPException(409, "revision_conflict")
    state = load_state(db, world, city, catalog)
    if body.technology in state.researched:
        raise HTTPException(409, "technology_completed")
    if db.scalar(select(Job.id).where(Job.world_id == world.id, Job.city_id == city.id,
                                      Job.kind == "research", Job.status == "active")):
        raise HTTPException(409, "research_capacity")
    facility = next((b for b in state.buildings if b.kind == rules.facility), None)
    if (facility is None or facility.level < node.facility_level
            or not set(node.requires) <= set(state.researched)):
        raise HTTPException(409, "research_prerequisites")
    assert state.plan is not None
    factor = research_factor(state, catalog, facility.number)
    if factor == 0:
        raise HTTPException(409, "research_facility_unavailable")
    cost = {r: amount * catalog.quantity_scale for r, amount in node.cost.items()}
    balances = {r: db.get(Balance, (world.id, city.id, r)) for r in cost}
    if any(balance is None or balance.amount < cost[r] for r, balance in balances.items()):
        raise HTTPException(409, "insufficient_resources")
    started, identifier = game_time(clock, now), uuid4()
    work = ceil_div(node.seconds * MICROSECOND, facility.level)
    for resource, amount in cost.items():
        balance = balances[resource]
        assert balance is not None
        balance.amount -= amount
        db.add(Ledger(world_id=world.id, city_id=city.id, resource=resource, delta=-amount,
                      reason="research_reservation", correlation_id=identifier, game_us=started))
    due = started + ceil_div(work * FACTOR, factor)
    job = Job(id=identifier, world_id=world.id, city_id=city.id, plot_number=facility.number,
              building=rules.facility, target_level=facility.level, status="active", started_us=started,
              due_us=due, cost=cost, kind="research", remaining_work_us=work, technology=body.technology)
    db.add(job)
    db.flush()
    db.add(ScheduledEvent(world_id=world.id, job_id=identifier, due_us=min(due, state.plan.end_us), done=False))
    db.flush()
    replan_city(db, world, city, catalog)
    clock.revision += 1
    notify(db, city, clock, "research_started", identifier)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
                         result={"job_id": str(identifier), "technology": body.technology, "cost": cost})


def overview(db: Session, world: World, account_id: UUID) -> ResearchView:
    membership = member(db, world.id, account_id)
    city, catalog = own_city(db, world.id, account_id), world_catalog(db, world)
    if catalog.research is None:
        raise HTTPException(409, "research_not_active")
    rules = catalog.research
    now, clock = datetime.now(UTC), world_clock(db, world)
    state, orders, trace = project_timeline(db, world, city, catalog, game_time(clock, now))
    assert state.plan is not None
    facility = next((b for b in state.buildings if b.kind == rules.facility), None)
    level = facility.level if facility else 0
    by_id = {o.identifier: o for o in orders}
    rows = list(db.scalars(select(Job).where(Job.world_id == world.id, Job.city_id == city.id,
        Job.kind == "research").order_by((Job.status == "active").desc(), Job.started_us.desc(), Job.id).limit(100)))
    jobs = []
    for row in rows:
        assert row.technology is not None and row.remaining_work_us is not None
        order = by_id.get(str(row.id))
        status = row.status
        due: int | None = row.due_us
        if order is not None:
            factor = research_factor(state, catalog, row.plot_number)
            if order.completed_us is not None:
                status, due = "completed", order.completed_us
            elif order.paused_reason or factor == 0:
                due = None
            else:
                estimate = ceil_div(order.remaining_work_us * FACTOR - order.work_residual, factor)
                due = state.time_us + estimate if estimate <= 365 * 24 * HOUR_US else None
        jobs.append(ResearchJob(id=row.id, technology=row.technology, status=status, due_us=due,
            remaining_work_us=order.remaining_work_us if order else row.remaining_work_us,
            paused_reason=order.paused_reason if order else row.paused_reason))
    busy = any(job.status == "active" for job in jobs)
    options = []
    for name, node in rules.technologies.items():
        completed = name in state.researched
        cost = {r: v * catalog.quantity_scale for r, v in node.cost.items()}
        active = any(job.status == "active" and job.technology == name for job in jobs)
        reason = ("technology_faction_locked" if node.faction and node.faction != membership.faction else
                  "research_capacity" if busy else "research_prerequisites"
                  if level < node.facility_level or not set(node.requires) <= set(state.researched) else
                  "research_facility_unavailable" if facility is None or state.plan.operating_factors.get(facility.number, 0) == 0 else
                  "insufficient_resources" if any(state.stocks[r] // Q < v for r, v in cost.items()) else None)
        options.append(ResearchOption(technology=name, definition=node,
            status="completed" if completed else "active" if active else "available" if reason is None else "locked",
            blocked_reason=None if completed or active else reason, cost=cost,
            duration_us=ceil_div(node.seconds * MICROSECOND, max(1, level))))
    return ResearchView(clock=clock_view(clock, now), simulated_us=state.time_us,
        catching_up=state.time_us < game_time(clock, now) or trace.pending_events,
        quantity_scale=catalog.quantity_scale, facility=rules.facility, facility_level=level,
        cancel_refund_percent=catalog.construction.cancel_refund_percent,
        output_bonuses={r: rules.output_bonus(state.researched, r) for r in RESOURCE_IDS},
        modifiers={key: rules.modifier(state.researched, key) for key in MODIFIER_CAPS},
        research_support_enabled=support_enabled(catalog),
        research_support_permille=research_speed_bonus(state, catalog) - research_speed_bonus(state, catalog, include_support=False),
        options=options, jobs=jobs)
