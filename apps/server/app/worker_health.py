"""Operator-visible progress of the simulation worker."""
from time import time
from typing import Literal
from datetime import UTC, datetime

from pydantic import BaseModel
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.service import world_clock
from app.npc.timeline import next_event
from app.security import cache
from app.simulation.clock import game_time
from app.simulation.models import Job, ScheduledEvent
from app.worlds.models import World
from app.worlds.service import world_catalog

HEARTBEAT_KEY = 'ironwinter:worker:last-success'
STALE_SECONDS = 120


class WorkerHealth(BaseModel):
    status: Literal['running', 'stale', 'unknown']
    age_seconds: int | None


class EventLag(BaseModel):
    next_due_us: int | None
    lag_us: int
    speed: int


def event_lag(db: Session, world: World) -> EventLag:
    clock = world_clock(db, world)
    at_us = game_time(clock, datetime.now(UTC))
    catalog = world_catalog(db, world)
    due = db.scalar(select(func.min(ScheduledEvent.due_us)).join(
        Job, (Job.id == ScheduledEvent.job_id) & (Job.world_id == ScheduledEvent.world_id),
    ).where(ScheduledEvent.world_id == world.id, ~ScheduledEvent.done, Job.status == 'active'))
    if catalog.npc is not None:
        event = next_event(db, world, catalog)
        if event is not None:
            due = min(due, event.due_us) if due is not None else event.due_us
    return EventLag(next_due_us=due, lag_us=max(0, at_us - due) if due is not None else 0,
                    speed=clock.speed)


def record_worker_progress() -> None:
    cache.set(HEARTBEAT_KEY, int(time()), ex=600)


def read_worker_health() -> WorkerHealth:
    try:
        raw = cache.get(HEARTBEAT_KEY)
        if not isinstance(raw, (bytes, str)):
            return WorkerHealth(status='unknown', age_seconds=None)
        age = max(0, int(time()) - int(raw))
    except (RedisError, ValueError):
        return WorkerHealth(status='unknown', age_seconds=None)
    return WorkerHealth(status='running' if age < STALE_SECONDS else 'stale', age_seconds=age)
