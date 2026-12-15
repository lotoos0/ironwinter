"""Durable bounded world catch-up and at-least-once scoped outbox publication."""
import json
import logging
import os
import signal
from datetime import UTC, datetime
from threading import Event
from time import perf_counter
from types import FrameType

from uuid import UUID

from redis.exceptions import RedisError
from sqlalchemy import delete, exists, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import sessions
from app.communication.service import purge
from app.models import LoginSession
from app.cities.service import settle_jobs
from app.economy.kernel import settle_world
from app.economy.models import EconomyCheckpoint
from app.security import cache
from app.simulation.models import Outbox, ScheduledEvent
from app.worlds.models import World
from app.worlds.models import WorldClock
from app.worlds.service import world_catalog
from app.simulation.clock import game_time
from app.npc.models import Camp
from app.npc.raids import Raid
from app.outposts.models import Outpost
from app.quests import schedule
from app.standings import FinalStandings, archive
from app.worlds.models import WorldSeason
from app.worker_health import record_worker_progress

stop = Event()
WORLD_BATCH_SIZE = 64
TRACE_TIMING = os.getenv("IRONWINTER_WORKER_TIMING") == "1"
logging.basicConfig(level=logging.INFO, format='{"level":"%(levelname)s","message":"%(message)s"}')


def shutdown(signum: int, frame: FrameType | None) -> None:
    stop.set()


def world_batch(db: Session, cursor: UUID | None) -> list[UUID]:
    query = select(World.id).where(exists().where(
        ScheduledEvent.world_id == World.id, ScheduledEvent.done.is_(False)) | exists().where(
        EconomyCheckpoint.world_id == World.id) | exists().where(
        Camp.world_id == World.id,Camp.next_us.is_not(None)) | exists().where(
        Raid.world_id == World.id,Raid.phase != "completed") | exists().where(
        Outpost.world_id == World.id) | exists().where(
        WorldSeason.world_id == World.id, ~exists().where(FinalStandings.world_id == WorldSeason.world_id)))
    if cursor:
        query = query.where(World.id > cursor)
    return list(db.scalars(query.order_by(World.id).limit(WORLD_BATCH_SIZE)))


def main() -> None:
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    cursor: UUID | None = None
    while not stop.is_set():
        try:
            started = perf_counter()
            with sessions.begin() as db:
                db.execute(delete(LoginSession).where(LoginSession.expires_at <= datetime.now(UTC)))
                purge(db, datetime.now(UTC))
                world_ids = world_batch(db,cursor)
            if TRACE_TIMING:
                logging.info("worker scan worlds=%d ms=%.1f", len(world_ids), (perf_counter() - started) * 1000)
            cursor = world_ids[-1] if len(world_ids) == WORLD_BATCH_SIZE else None
            for world_id in world_ids:
                if stop.is_set():
                    break
                started = perf_counter()
                acquired = process_world(world_id)
                if TRACE_TIMING:
                    logging.info("worker world=%s acquired=%s ms=%.1f",
                                 world_id, acquired, (perf_counter() - started) * 1000)
            if not stop.is_set() and publish_outbox():
                record_worker_progress()
        except SQLAlchemyError:
            logging.error("Worker database operation failed; retrying")
        except RedisError:
            logging.error("Worker heartbeat unavailable; retrying")
        stop.wait(1)


def process_world(world_id: UUID) -> bool:
    with sessions.begin() as db:
        world = db.scalar(select(World).where(World.id == world_id)
                           .with_for_update(skip_locked=True))
        if world:
            catalog = world_catalog(db, world)
            now = datetime.now(UTC)
            clock = db.get_one(WorldClock, world.id)
            target_us = game_time(clock, now)
            season = schedule(db, world)
            closing = (season is not None and target_us >= season.window.end_us
                       and db.get(FinalStandings, world.id) is None)
            if catalog.survival is not None:
                if closing and season is not None:
                    target_us = season.window.end_us
                pending = settle_world(db, world, catalog, target_us, checkpoint_only=not closing)
            else:
                pending = settle_jobs(db, world, now)
            if closing and season is not None and not pending:
                archive(db, world, season.window)
        return world is not None


def publish_outbox(world_id: UUID | None = None) -> bool:
    try:
        with sessions.begin() as db:
            query = select(Outbox).where(Outbox.published.is_(False))
            if world_id is not None:
                query = query.where(Outbox.world_id == world_id)
            entries = db.scalars(query.order_by(Outbox.id).limit(100).with_for_update(skip_locked=True))
            for entry in entries:
                cache.publish(f"world:{entry.world_id}:account:{entry.account_id}", json.dumps({
                    "id": str(entry.id), "revision": entry.revision,
                    "kind": entry.kind, "payload": entry.payload,
                }))
                entry.published = True
        return True
    except RedisError:
        logging.error("Outbox publication unavailable; entries retained for retry")
        return False


if __name__ == "__main__":
    main()
