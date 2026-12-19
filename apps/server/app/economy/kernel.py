"""Transactional survival/work integration. Callers hold the world lock."""
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.cities.models import City, Plot
from app.content import Catalog
from app.commanders import civic_progress
from app.economy.engine import FACTOR, State, Trace, advance, ceil_div, release_plan
from app.economy.models import EconomyCheckpoint
from app.economy.persistence import load_state, save_state
from app.economy.timeline import TimelineTrace, WorkOrder, advance_timeline, merge_trace, research_factor
from app.simulation.models import Job, Outbox, ScheduledEvent
from app.weather.engine import HOUR_US
from app.weather.persistence import save_weather
from app.worlds.models import World, WorldClock
from app.military.persistence import complete_recruitment
from app.exploration.missions import Mission
from app.research.support import enabled as support_enabled


def replan_city(db: Session, world: World, city: City, catalog: Catalog) -> State:
    """After a settled command changes stocks/jobs/settings, refund then replan."""
    return replan_loaded_city(db, world, city, catalog, load_state(db, world, city, catalog))


def replan_loaded_city(db: Session, world: World, city: City, catalog: Catalog, state: State) -> State:
    """Replan the current transaction's city state with all command changes applied."""
    trace = Trace()
    release_plan(state, trace)
    part = advance(state, catalog, state.time_us)
    for key, delta in part.ledger.items():
        trace.ledger[key] = trace.ledger.get(key, 0) + delta
    save_state(db, world, city, catalog, state, trace)
    if catalog.rail is not None:
        # A heat/crew/facility change can advance a rail repair's completion.
        # Refresh durable wakes now so another city's train cannot pass its
        # actual completion boundary before the infrastructure owner wakes.
        # save_state flushed this exact state under the same world lock. Keep
        # the two ledger boundaries but avoid decoding the checkpoint again.
        _settle_loaded_economy(db, world, city, catalog, state, state.time_us, max_segments=128)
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
                                work_residual=job.work_residual, technology=job.technology))
    return jobs, orders


def project_timeline(db: Session, world: World, city: City, catalog: Catalog, target_us: int,
                     *, max_segments: int = 128,
                     plots: list[Plot] | None = None) -> tuple[State, list[WorkOrder], TimelineTrace]:
    state = load_state(db, world, city, catalog, plots=plots)
    _, orders = work_orders(db, world, city)
    boundary_us = None
    if catalog.npc is not None:
        from app.npc.timeline import next_event
        event = next_event(db,world,catalog)
        boundary_us = event.due_us if event else None
    elif catalog.exploration is not None:
        from app.exploration.mission_queue import next_mission
        mission = next_mission(db, world.id, city.id)
        boundary_us = mission.due_us if mission else None
    pending = boundary_us is not None and boundary_us <= target_us
    projected_target = min(target_us, boundary_us) if pending and boundary_us is not None else target_us
    if support_enabled(catalog):
        from app.research.support_persistence import advance_city
        result = advance_city(db, world, city, catalog, state, orders, projected_target,
                              max_segments=max_segments, persist=False)
    else:
        result = advance_timeline(state, catalog, orders, projected_target, max_segments=max_segments)
    result.commander_progress = civic_progress.research(db, world, city, catalog, state, orders, persist=False)
    result.pending_events = pending
    return state, orders, result


def settle_timeline(db: Session, world: World, city: City, catalog: Catalog, target_us: int,
                    *, max_segments: int = 128) -> tuple[State, TimelineTrace]:
    if max_segments < 1:
        raise ValueError("Invalid city timeline budget")
    if catalog.npc is not None:
        from app.npc.timeline import settle_events
        pending=settle_events(db,world,catalog,target_us,max_segments=max_segments)
        if pending:
            return load_state(db,world,city,catalog),TimelineTrace(pending_events=True)
        return settle_economy_timeline(db,world,city,catalog,target_us,max_segments=max_segments)
    if catalog.exploration is None:
        return settle_economy_timeline(db, world, city, catalog, target_us, max_segments=max_segments)
    from app.exploration.mission_queue import apply_step, next_mission
    total = TimelineTrace()
    for _ in range(128):
        mission = next_mission(db, world.id, city.id)
        boundary = min(target_us, mission.due_us) if mission else target_us
        state, part = settle_economy_timeline(db, world, city, catalog, boundary,
            max_segments=max(1, max_segments - total.economy.segments))
        merge_trace(total.economy, part.economy)
        total.completed.extend(part.completed)
        if state.time_us < boundary:
            total.pending_events = mission is not None and mission.due_us <= target_us
            return state, total
        if mission is None or mission.due_us > target_us:
            return state, total
        apply_step(db, world, city, catalog, mission)
        if total.economy.segments >= max_segments:
            break
    remaining = next_mission(db, world.id, city.id)
    total.pending_events = remaining is not None and remaining.due_us <= target_us
    return load_state(db, world, city, catalog), total


def settle_economy_timeline(db: Session, world: World, city: City, catalog: Catalog, target_us: int,
                            *, max_segments: int = 128) -> tuple[State, TimelineTrace]:
    state = load_state(db, world, city, catalog)
    return state, _settle_loaded_economy(db, world, city, catalog, state, target_us, max_segments=max_segments)


def _settle_loaded_economy(db: Session, world: World, city: City, catalog: Catalog, state: State,
                           target_us: int, *, max_segments: int) -> TimelineTrace:
    jobs, orders = work_orders(db, world, city)
    if support_enabled(catalog):
        from app.research.support_persistence import advance_city
        result = advance_city(db, world, city, catalog, state, orders, target_us,
                              max_segments=max_segments, persist=True)
    else:
        result = advance_timeline(state, catalog, orders, target_us, max_segments=max_segments)
    result.commander_progress = civic_progress.research(db, world, city, catalog, state, orders, persist=True)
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
            elif job.kind in {'rail', 'rail_repair'}:
                from app.logistics.work import complete
                complete(db, world, city, job, order.completed_us)
            elif job.kind != "research":
                plot.level = order.target_level
            job.status, job.due_us = "completed", order.completed_us
            clock.revision += 1
            db.add(Outbox(world_id=world.id, account_id=city.account_id, revision=clock.revision,
                          kind={"repair": "repair_completed", "recruitment": "recruitment_completed", "research": "research_completed", "rail": "rail_completed", "rail_repair": "rail_completed"}.get(job.kind, "construction_completed"),
                          payload={"entity_id": str(job.id)}, published=False))
        else:
            # An estimate while staffed; a paused order wakes at the next hourly
            # allocation boundary. Completion is decided by remaining work only.
            factor = state.plan.operating_factors.get(job.plot_number, FACTOR) if job.kind in {"recruitment", "research", "rail", "rail_repair"} else FACTOR
            if job.kind == "research":
                factor = research_factor(state, catalog, job.plot_number)
            estimate = (state.plan.end_us - state.time_us if order.paused_reason or factor == 0 else
                        ceil_div(order.remaining_work_us * FACTOR - order.work_residual, factor))
            if job.kind in {"recruitment", "research", "rail", "rail_repair"}:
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
    return result


def settle_world(db: Session, world: World, catalog: Catalog, target_us: int,
                 *, checkpoint_only: bool = False, city_limit: int = 64,
                 max_segments: int = 128) -> bool:
    """Fair bounded catch-up; idle worker checkpoints occur at whole hours.

    A due job wakes its city between hourly checkpoints. Polling never writes
    economy rows; commands use exact-time settlement of their own city.
    """
    if city_limit < 1:
        raise ValueError("Invalid city catch-up budget")
    if catalog.npc is not None:
        from app.npc.timeline import settle_events
        if settle_events(db,world,catalog,target_us,max_segments=max_segments):
            return True
    hour = target_us // HOUR_US * HOUR_US
    due_job = exists().where(Job.world_id == world.id, Job.city_id == EconomyCheckpoint.city_id,
                              Job.status == "active", ScheduledEvent.world_id == Job.world_id,
                              ScheduledEvent.job_id == Job.id, ScheduledEvent.done.is_(False),
                              ScheduledEvent.due_us <= target_us)
    due_mission = exists().where(Mission.world_id == world.id, Mission.city_id == EconomyCheckpoint.city_id,
        Mission.status != "completed", Mission.due_us <= target_us)
    query = select(EconomyCheckpoint).where(EconomyCheckpoint.world_id == world.id)
    if checkpoint_only:
        query = query.where((EconomyCheckpoint.settled_us < hour) | due_job | due_mission)
    else:
        query = query.where((EconomyCheckpoint.settled_us < target_us) | due_mission)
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
            mission_due = db.scalar(select(Mission.id).where(Mission.world_id == world.id, Mission.city_id == city.id,
                Mission.status != "completed", Mission.due_us <= target_us).limit(1))
            if event_due is None and mission_due is None:
                target = hour
        state, trace = settle_timeline(db, world, city, catalog, target, max_segments=max_segments)
        pending |= state.time_us < target or trace.pending_events
        latest = max(latest, state.time_us)
    if checkpoints:
        save_weather(db, world, latest)
    if catalog.outposts is not None:
        from app.outposts.persistence import settle_remote_world
        pending |= settle_remote_world(db, world, catalog, target_us,
            checkpoint_only=checkpoint_only, limit=city_limit, max_segments=max_segments)
    return pending
