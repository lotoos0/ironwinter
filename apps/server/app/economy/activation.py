"""Explicit development-world activation; never silently replaces legacy rules."""
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from uuid import UUID

from app.admin.service import AdminCommand, audit, development_world
from app.cities.models import City
from app.cities.service import settle_jobs, world_clock
from app.content import catalog_id, load_catalog
from app.economy.persistence import initialize_state
from app.simulation.clock import game_time
from app.simulation.models import Job
from app.weather.engine import sample
from app.weather.persistence import save_weather
from app.worlds.models import CatalogVersion
from app.worlds.schemas import CommandResult
from app.worlds.service import clock_view, world_catalog


def activate_survival(db: Session, actor_id: UUID, world_id: UUID, body: AdminCommand) -> CommandResult:
    world = development_world(db, actor_id, world_id)
    if world_catalog(db, world).survival is not None:
        raise HTTPException(409, "survival_already_active")
    now = datetime.now(UTC)
    if settle_jobs(db, world, now):
        raise HTTPException(409, "catchup_pending")
    clock = world_clock(db, world)
    if body.expected_revision is not None and clock.revision != body.expected_revision:
        raise HTTPException(409, "revision_conflict")
    active = db.scalar(select(func.count()).select_from(Job).where(Job.world_id == world_id, Job.status == "active"))
    if active:
        raise HTTPException(409, "catalog_upgrade_requires_idle_world")
    try:
        catalog = load_catalog("survival-1")
    except (OSError, ValueError) as error:
        raise HTTPException(409, "catalog_unavailable") from error
    version_id = catalog_id(catalog)
    db.execute(insert(CatalogVersion).values(id=version_id, data=catalog.model_dump(exclude_unset=True))
               .on_conflict_do_nothing(index_elements=[CatalogVersion.id]))
    previous = world.catalog_id
    world.catalog_id = version_id
    db.flush()
    target_us = game_time(clock, now)
    for city in db.scalars(select(City).where(City.world_id == world_id).order_by(City.id)):
        city.region = sample(world.seed, city.id.hex, "city-region") % 64
        initialize_state(db, world, city, catalog, target_us)
    save_weather(db, world, target_us)
    clock.revision += 1
    audit(db, actor_id, world_id, "development_survival_activated", body.reason,
           {"previous_catalog_id": previous, "catalog_id": version_id, "activated_at_us": target_us})
    return CommandResult(world_id=world_id, clock=clock_view(clock, now),
                          result={"catalog_id": version_id, "activated_at_us": target_us})
