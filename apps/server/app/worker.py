"""Durable bounded world catch-up and at-least-once scoped outbox publication."""
import json
import logging
import signal
from datetime import UTC, datetime
from threading import Event
from types import FrameType

from uuid import UUID

from redis.exceptions import RedisError
from sqlalchemy import delete, exists, select
from sqlalchemy.exc import SQLAlchemyError

from app.database import sessions
from app.models import LoginSession
from app.cities.service import settle_jobs
from app.security import cache
from app.simulation.models import Outbox, ScheduledEvent
from app.worlds.models import World

stop = Event()
logging.basicConfig(level=logging.INFO, format='{"level":"%(levelname)s","message":"%(message)s"}')


def shutdown(signum: int, frame: FrameType | None) -> None:
    stop.set()


def main() -> None:
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    cursor: UUID | None = None
    while not stop.is_set():
        try:
            with sessions.begin() as db:
                db.execute(delete(LoginSession).where(LoginSession.expires_at <= datetime.now(UTC)))
                query = select(World.id).where(exists().where(
                    ScheduledEvent.world_id == World.id, ScheduledEvent.done.is_(False)))
                if cursor:
                    query = query.where(World.id > cursor)
                world_ids = list(db.scalars(query.order_by(World.id).limit(64)))
            cursor = world_ids[-1] if world_ids else None
            for world_id in world_ids:
                if stop.is_set():
                    break
                process_world(world_id)
            publish_outbox()
        except SQLAlchemyError:
            logging.error("Worker database operation failed; retrying")
        stop.wait(1)


def process_world(world_id: UUID) -> None:
    with sessions.begin() as db:
        world = db.scalar(select(World).where(World.id == world_id)
                           .with_for_update(skip_locked=True))
        if world:
            settle_jobs(db, world, datetime.now(UTC))


def publish_outbox() -> None:
    try:
        with sessions.begin() as db:
            entries = db.scalars(select(Outbox).where(Outbox.published.is_(False))
                                  .order_by(Outbox.id).limit(100).with_for_update(skip_locked=True))
            for entry in entries:
                cache.publish(f"world:{entry.world_id}:account:{entry.account_id}", json.dumps({
                    "id": str(entry.id), "revision": entry.revision,
                    "kind": entry.kind, "payload": entry.payload,
                }))
                entry.published = True
    except RedisError:
        logging.error("Outbox publication unavailable; entries retained for retry")


if __name__ == "__main__":
    main()
