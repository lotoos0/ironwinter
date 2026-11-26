"""Transactional survival/work integration. Callers hold the world lock."""
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.cities.models import City, Plot
from app.content import Catalog
from app.economy.engine import FACTOR, State, Trace, advance, ceil_div, release_plan
from app.economy.models import EconomyCheckpoint
from app.economy.persistence import load_state, save_state
from app.economy.timeline import TimelineTrace, WorkOrder, advance_timeline
from app.simulation.models import Job, Outbox, ScheduledEvent
from app.weather.engine import HOUR_US
from app.weather.persistence import save_weather
from app.worlds.models import World, WorldClock
from app.military.persistence import complete_recruitment


def replan_city(db: Session, world: World, city: City, catalog: Catalog) -> State:
    """After a settled command changes stocks/jobs/settings, refund then replan."""
    state = load_state(db, world, city, catalog)
    trace = Trace()
    release_plan(state, trace)
    part = advance(state, catalog, state.time_us)
    for key, delta in part.ledger.items():
        trace.ledger[key] = trace.ledger.get(key, 0) + delta
    save_state(db, world, city, catalog, state, trace)
    return state


def work_orders(db: Session, world: World, city: City) -> tuple[list[Job], list[WorkOrder]]:
    jobs = list(db.scalars(select(Job).where(Job.world_id == world.id, Job.city_id == city.id,
                                             Job.status == "active").order_by(Job.started_us, Job.id)))
    orders = []
    for job in jobs:
        plot = db.get(Plot, (world.id, city.id, job.plot_number))
        if plot is None or plot.building != job.building or job.remaining_work_us is None:
            raise RuntimeError("Invalid survival work order")
        orders.append(WorkOrder(str(job.id), job.plot_number, job.building, job.target_level,
                                plot.ring, job.started_us, job.remaining_work_us, job.kind,
                                paused_reason=job.paused_reason, unit=job.unit, count=job.unit_count,
                                work_residual=job.work_residual))
    return jobs, orders


def project_timeline(db: Session, world: World, city: City, catalog: Catalog, target_us: int,
                     *, max_segments: int = 128) -> tuple[State, list[WorkOrder], TimelineTrace]:
    state = load_state(db, world, city, catalog)
    _, orders = work_orders(db, world, city)
    result = advance_timeline(state, catalog, orders, target_us, max_segments=max_segments)
    return state, orders, result


def settle_timeline(db: Session, world: World, city: City, catalog: Catalog, target_us: int,
                    *, max_segments: int = 128) -> tuple[State, TimelineTrace]:
    state = load_state(db, world, city, catalog)
    jobs, orders = work_orders(db, world, city)
    result = advance_timeline(state, catalog, orders, target_us, max_segments=max_segments)
    by_identifier = {order.identifier: order for order in orders}
    clock = db.get(WorldClock, world.id)
    assert clock is not None and state.plan is not None
    for job in jobs:
        order = by_identifier[str(job.id)]
        job.remaining_work_us, job.paused_reason = order.remaining_work_us, order.paused_reason
        job.work_residual = order.work_residual
        completed = order.completed_us is not None
        events = list(db.scalars(select(ScheduledEvent).where(
            ScheduledEvent.world_id == world.id, ScheduledEvent.job_id == job.id,
            ScheduledEvent.done.is_(False))))
        if not events:
            raise RuntimeError("Survival job has no durable wake event")
        if completed:
            assert order.completed_us is not None
            plot = db.get(Plot, (world.id, city.id, order.plot))
            assert plot is not None
            if job.kind == "recruitment":
                complete_recruitment(db, city, job, order.completed_us)
            else:
                plot.level = order.target_level
            job.status, job.due_us = "completed", order.completed_us
            clock.revision += 1
            db.add(Outbox(world_id=world.id, account_id=city.account_id, revision=clock.revision,
                          kind={"repair": "repair_completed", "recruitment": "recruitment_completed"}.get(job.kind, "construction_completed"),
                          payload={"entity_id": str(job.id)}, published=False))
        else:
            # An estimate while staffed; a paused order wakes at the next hourly
            # allocation boundary. Completion is decided by remaining work only.
            factor = state.plan.operating_factors.get(job.plot_number, FACTOR) if job.kind == "recruitment" else FACTOR
            estimate = (state.plan.end_us - state.time_us if order.paused_reason or factor == 0 else
                        ceil_div(order.remaining_work_us * FACTOR - order.work_residual, factor))
            if job.kind == "recruitment":
                estimate = min(estimate, state.plan.end_us - state.time_us)
            job.due_us = max(job.started_us + 1, state.time_us + estimate)
        for event in events:
            event.done = completed
            if not completed:
                event.due_us = (state.plan.end_us if order.paused_reason
                                else min(state.plan.end_us, job.due_us))
    # Apply authoritative plot identities/levels before save_state verifies and
    # writes their simulated conditions. All effects share this transaction.
    db.flush()
    save_state(db, world, city, catalog, state, result.economy)
    return state, result


def settle_world(db: Session, world: World, catalog: Catalog, target_us: int,
                 *, checkpoint_only: bool = False, city_limit: int = 64,
                 max_segments: int = 128) -> bool:
    """Fair bounded catch-up; idle worker checkpoints occur at whole hours.

    A due job wakes its city between hourly checkpoints. Polling never writes
    economy rows; commands use exact-time settlement of their own city.
    """
    if city_limit < 1:
        raise ValueError("Invalid city catch-up budget")
    hour = target_us // HOUR_US * HOUR_US
    due_job = exists().where(Job.world_id == world.id, Job.city_id == EconomyCheckpoint.city_id,
                              Job.status == "active", ScheduledEvent.world_id == Job.world_id,
                              ScheduledEvent.job_id == Job.id, ScheduledEvent.done.is_(False),
                              ScheduledEvent.due_us <= target_us)
    query = select(EconomyCheckpoint).where(EconomyCheckpoint.world_id == world.id)
    if checkpoint_only:
        query = query.where((EconomyCheckpoint.settled_us < hour) | due_job)
    else:
        query = query.where(EconomyCheckpoint.settled_us < target_us)
    checkpoints = list(db.scalars(query.order_by(EconomyCheckpoint.settled_us, EconomyCheckpoint.city_id)
                                  .limit(city_limit + 1)))
    pending = len(checkpoints) > city_limit
    latest = 0
    for checkpoint in checkpoints[:city_limit]:
        city = db.get(City, checkpoint.city_id)
        if city is None or city.world_id != world.id:
            raise RuntimeError("Invalid city checkpoint")
        target = target_us
        if checkpoint_only:
            event_due = db.scalar(select(ScheduledEvent.id).join(Job, Job.id == ScheduledEvent.job_id).where(
                Job.world_id == world.id, Job.city_id == city.id, Job.status == "active",
                ScheduledEvent.world_id == world.id, ScheduledEvent.done.is_(False),
                ScheduledEvent.due_us <= target_us).limit(1))
            if event_due is None:
                target = hour
        state, _ = settle_timeline(db, world, city, catalog, target, max_segments=max_segments)
        pending |= state.time_us < target
        latest = max(latest, state.time_us)
    if checkpoints:
        save_weather(db, world, latest)
    return pending
