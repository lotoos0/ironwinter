"""Authenticated city survival commands, reusable by transport/controllers."""
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import Balance, Ledger, Plot
from app.cities.service import construction_capacity, notify, own_city, plots_for, repair_quote, settle_command, world_clock
from app.content import SECTORS
from app.economy.engine import Trace, advance, release_plan
from app.economy.kernel import replan_city, settle_timeline
from app.economy.models import WorkforcePriority
from app.economy.persistence import save_state
from app.simulation.clock import game_time
from app.simulation.models import Job, ScheduledEvent
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, world_catalog

Sector = Literal["heating", "food", "extraction", "industry", "civic", "construction"]


class SurvivalCommand(Command):
    setting: int = Field(ge=1, le=5)
    automation: bool
    reserve_hours: int = Field(ge=1, le=72)
    priorities: list[Sector] = Field(min_length=6, max_length=6)

    @model_validator(mode="after")
    def all_sectors(self) -> "SurvivalCommand":
        if set(self.priorities) != set(SECTORS):
            raise ValueError("All six distinct workforce sectors are required")
        return self


class RepairCommand(Command):
    plot: int = Field(ge=0, le=11)
    expected_condition: int = Field(ge=0, le=1000)


def configure_survival(db: Session, world: World, account_id: UUID, body: SurvivalCommand) -> CommandResult:
    city, catalog = own_city(db, world.id, account_id), world_catalog(db, world)
    if catalog.survival is None:
        raise HTTPException(409, "survival_not_active")
    now, clock = datetime.now(UTC), world_clock(db, world)
    if settle_command(db, world, city, catalog, now):
        raise HTTPException(409, "catchup_pending")
    if body.expected_revision is not None and body.expected_revision != clock.revision:
        raise HTTPException(409, "revision_conflict")
    state, _ = settle_timeline(db, world, city, catalog, game_time(clock, now))
    generator = next(b for b in state.buildings if b.kind == "generator")
    if body.setting > generator.level:
        raise HTTPException(409, "generator_setting_locked")
    trace = Trace()
    release_plan(state, trace)
    state.setting, state.automation, state.reserve_hours = body.setting, body.automation, body.reserve_hours
    state.priorities = list(body.priorities)
    for priority, sector in enumerate(body.priorities):
        row = db.get(WorkforcePriority, (world.id, city.id, sector))
        assert row is not None
        row.priority = priority
    part = advance(state, catalog, state.time_us)
    for key, delta in part.ledger.items():
        trace.ledger[key] = trace.ledger.get(key, 0) + delta
    save_state(db, world, city, catalog, state, trace)
    clock.revision += 1
    notify(db, city, clock, "survival_configured", city.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={"city_id": str(city.id)})


def start_repair(db: Session, world: World, account_id: UUID, body: RepairCommand) -> CommandResult:
    city, catalog = own_city(db, world.id, account_id), world_catalog(db, world)
    if catalog.survival is None:
        raise HTTPException(409, "survival_not_active")
    now, clock = datetime.now(UTC), world_clock(db, world)
    if settle_command(db, world, city, catalog, now):
        raise HTTPException(409, "catchup_pending")
    if body.expected_revision is not None and body.expected_revision != clock.revision:
        raise HTTPException(409, "revision_conflict")
    plot = db.get(Plot, (world.id, city.id, body.plot))
    assert plot is not None
    if plot.building is None or plot.level == 0 or plot.condition == 1000:
        raise HTTPException(409, "repair_not_needed")
    if plot.condition != body.expected_condition:
        raise HTTPException(409, "repair_quote_changed")
    if db.scalar(select(Job.id).where(Job.world_id == world.id, Job.city_id == city.id,
                                     Job.plot_number == body.plot, Job.status == "active", Job.kind.in_(["construction", "repair"]))):
        raise HTTPException(409, "plot_busy")
    active = db.scalar(select(func.count()).select_from(Job).where(
        Job.world_id == world.id, Job.city_id == city.id, Job.status == "active", Job.kind.in_(["construction", "repair", "rail", "rail_repair"]))) or 0
    if active >= construction_capacity(catalog, city, plots_for(db, city)):
        raise HTTPException(409, "construction_capacity")
    repair = repair_quote(catalog, plot)
    assert repair is not None
    cost = repair.cost
    balances = {resource: db.get(Balance, (world.id, city.id, resource)) for resource in cost}
    if any(balance is None or balance.amount < cost[resource] for resource, balance in balances.items()):
        raise HTTPException(409, "insufficient_resources")
    job_id, started = uuid4(), game_time(clock, now)
    duration = repair.duration_us
    for resource, amount in cost.items():
        balance = balances[resource]
        assert balance is not None
        balance.amount -= amount
        db.add(Ledger(world_id=world.id, city_id=city.id, resource=resource, delta=-amount,
                      reason="repair_reservation", correlation_id=job_id, game_us=started))
    job = Job(id=job_id, world_id=world.id, city_id=city.id, plot_number=body.plot,
               building=plot.building, target_level=plot.level, status="active", started_us=started,
               due_us=started + duration, cost=cost, kind="repair", remaining_work_us=duration)
    db.add(job)
    db.flush()
    db.add(ScheduledEvent(world_id=world.id, job_id=job_id, due_us=job.due_us, priority=0, done=False))
    db.flush()
    replan_city(db, world, city, catalog)
    clock.revision += 1
    notify(db, city, clock, "repair_started", job_id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
                          result={"job_id": str(job_id), "due_us": job.due_us, "cost": cost})
