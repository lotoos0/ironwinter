from datetime import UTC, datetime
from uuid import UUID
from typing import Any

from fastapi import HTTPException
from pydantic import Field, StrictInt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.admin.models import AdminAudit
from app.cities.models import Balance, City, Ledger
from app.cities.service import settle_jobs, world_clock
from app.content import RESOURCE_IDS
from app.models import Account
from app.simulation.clock import MICROSECOND, game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, world_catalog


class AdminCommand(Command):
    reason: str = Field(min_length=8, max_length=300)


class AdvanceTime(AdminCommand):
    seconds: int = Field(gt=0, le=180 * 86400)


class GrantResources(AdminCommand):
    city_id: UUID
    amounts: dict[str, StrictInt] = Field(min_length=1, max_length=8)


def require_admin(db: Session, account_id: UUID) -> Account:
    account = db.scalar(select(Account).where(Account.id == account_id)
                         .with_for_update(key_share=True).execution_options(populate_existing=True))
    if account is None or not account.is_admin:
        raise HTTPException(403, "administrator_required")
    return account


def audit(db: Session, actor_id: UUID, world_id: UUID | None, action: str,
          reason: str, details: dict[str, Any]) -> None:
    db.add(AdminAudit(actor_id=actor_id, world_id=world_id, action=action, reason=reason,
                      details=details, created_at=datetime.now(UTC)))


def development_world(db: Session, actor_id: UUID, world_id: UUID) -> World:
    require_admin(db, actor_id)
    world = db.scalar(select(World).where(World.id == world_id).with_for_update())
    if world is None:
        raise HTTPException(404, "world_not_found")
    if world.mode != "development":
        raise HTTPException(403, "development_world_required")
    return world


def advance_time(db: Session, actor_id: UUID, world_id: UUID, body: AdvanceTime) -> CommandResult:
    world = development_world(db, actor_id, world_id)
    clock = world_clock(db, world)
    if body.expected_revision is not None and body.expected_revision != clock.revision:
        raise HTTPException(409, "revision_conflict")
    now = datetime.now(UTC)
    before = game_time(clock, now)
    clock.game_us = before + body.seconds * MICROSECOND
    clock.wall_anchor = now
    clock.revision += 1
    catching_up = settle_jobs(db, world, now)
    audit(db, actor_id, world_id, "development_time_advanced", body.reason,
           {"before_us": before, "after_us": clock.game_us, "seconds": body.seconds})
    return CommandResult(world_id=world_id, clock=clock_view(clock, now),
                          result={"catching_up": catching_up})


def grant_resources(db: Session, actor_id: UUID, world_id: UUID, key: UUID,
                    body: GrantResources) -> CommandResult:
    world = development_world(db, actor_id, world_id)
    clock = world_clock(db, world)
    if body.expected_revision is not None and body.expected_revision != clock.revision:
        raise HTTPException(409, "revision_conflict")
    now = datetime.now(UTC)
    if settle_jobs(db, world, now):
        raise HTTPException(409, "catchup_pending")
    city = db.get(City, body.city_id)
    if city is None or city.world_id != world_id:
        raise HTTPException(404, "city_not_found")
    catalog = world_catalog(db, world)
    capacity = catalog.base_capacity * catalog.quantity_scale
    state = None
    if catalog.survival is not None:
        from app.economy.kernel import settle_timeline
        from app.economy.engine import INVENTORY_DENOMINATOR as Q
        state, _ = settle_timeline(db, world, city, catalog, game_time(clock, now))
        assert state.plan is not None
        capacity = state.plan.capacities["coal"] // Q
    for resource, amount in body.amounts.items():
        if resource not in RESOURCE_IDS or amount <= 0 or amount > capacity:
            raise HTTPException(422, "invalid_resource_grant")
        balance = db.get(Balance, (world_id, city.id, resource))
        assert balance is not None
        if ((state.total(resource) + amount * Q > capacity * Q) if state is not None
                else balance.amount + amount > capacity):
            raise HTTPException(409, "storage_capacity")
        balance.amount += amount
        db.add(Ledger(world_id=world_id, city_id=city.id, resource=resource, delta=amount,
                      reason="admin_development_grant", correlation_id=key,
                      game_us=game_time(clock, now)))
    db.flush()
    if catalog.survival is not None:
        from app.economy.kernel import replan_city
        replan_city(db, world, city, catalog)
    clock.revision += 1
    audit(db, actor_id, world_id, "development_resources_generated", body.reason,
           {"city_id": str(city.id), "amounts": body.amounts, "correlation_id": str(key)})
    return CommandResult(world_id=world_id, clock=clock_view(clock, now), result={"granted": body.amounts})
