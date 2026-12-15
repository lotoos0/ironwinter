"""Operator-visible progress of the simulation worker."""
from time import time
from typing import Literal

from pydantic import BaseModel
from redis.exceptions import RedisError

from app.security import cache

HEARTBEAT_KEY = 'ironwinter:worker:last-success'
STALE_SECONDS = 120


class WorkerHealth(BaseModel):
    status: Literal['running', 'stale', 'unknown']
    age_seconds: int | None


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
