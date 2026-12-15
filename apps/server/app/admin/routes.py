from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select

from app.admin.models import AdminAudit
from app.admin.service import AdvanceTime, GrantResources, advance_time, grant_resources, require_admin
from app.admin.service import AdminCommand
from app.season_rollover import RolloverSeason, rollover
from app.economy.activation import activate_survival
from app.models import LoginSession
from app.security import DB, command_session, current_session
from app.worlds.routes import Key
from app.worlds.schemas import CommandResult, CreateWorld
from app.worlds.service import create_world, execute_command, visible_world
from app.worker_health import EventLag, WorkerHealth, event_lag, read_worker_health
from app.security import rate_limit

router = APIRouter(prefix="/api/v1/admin", tags=["game master"])
Commander = Annotated[LoginSession, Depends(command_session)]
Reader = Annotated[LoginSession, Depends(current_session)]


@router.get("/worker-health")
def worker_health(db: DB, actor: Reader) -> WorkerHealth:
    require_admin(db, actor.account_id)
    return read_worker_health()


@router.get("/worlds/{world_id}/event-lag")
def world_event_lag(world_id: UUID, db: DB, actor: Reader) -> EventLag:
    require_admin(db, actor.account_id)
    rate_limit(str(actor.account_id), namespace='event-lag', limit=30)
    return event_lag(db, visible_world(db, world_id, actor.account_id, lock=False))


@router.post("/worlds/{world_id}/season/rollover", response_model=CommandResult, status_code=201)
def next_season(world_id: UUID, body: RolloverSeason, db: DB, actor: Commander, key: Key) -> CommandResult:
    require_admin(db, actor.account_id)
    return execute_command(db, actor.account_id, key, ["season-rollover", str(world_id), body.model_dump()],
                           lambda: rollover(db, world_id, actor.account_id, body))


class AuditView(BaseModel):
    id: UUID
    actor_id: UUID
    world_id: UUID | None
    action: str
    reason: str
    details: dict[str, Any]
    created_at: datetime


@router.post("/worlds", response_model=CommandResult, status_code=201)
def new_world(body: CreateWorld, db: DB, actor: Commander, key: Key) -> CommandResult:
    require_admin(db, actor.account_id)
    payload = body.model_dump()
    if body.season_days is None:
        payload.pop("season_days")
    # Keep the existing receipt hash when manual time is not requested.
    if not body.manual_clock:
        payload.pop("manual_clock")
    equivalent_requests: tuple[object, ...] = ()
    if not body.manual_clock and body.seed is None and body.season_days is None:
        previous_payload = {key: value for key, value in payload.items() if key != "seed"}
        equivalent_requests = (["create_world", previous_payload],)
    return execute_command(db, actor.account_id, key, ["create_world", payload],
                            lambda: create_world(db, actor.account_id, body),
                            equivalent_requests=equivalent_requests)


@router.post("/worlds/{world_id}/advance", response_model=CommandResult)
def advance(world_id: UUID, body: AdvanceTime, db: DB, actor: Commander, key: Key) -> CommandResult:
    require_admin(db, actor.account_id)
    return execute_command(db, actor.account_id, key, ["advance", str(world_id), body.model_dump()],
                            lambda: advance_time(db, actor.account_id, world_id, body))


@router.post("/worlds/{world_id}/resources", response_model=CommandResult)
def resources(world_id: UUID, body: GrantResources, db: DB, actor: Commander, key: Key) -> CommandResult:
    require_admin(db, actor.account_id)
    return execute_command(db, actor.account_id, key, ["grant", str(world_id), body.model_dump(mode="json")],
                            lambda: grant_resources(db, actor.account_id, world_id, key, body))


@router.post("/worlds/{world_id}/survival", response_model=CommandResult)
def survival(world_id: UUID, body: AdminCommand, db: DB, actor: Commander, key: Key) -> CommandResult:
    require_admin(db, actor.account_id)
    return execute_command(db, actor.account_id, key, ["activate_survival", str(world_id), body.model_dump()],
                            lambda: activate_survival(db, actor.account_id, world_id, body))


@router.get("/audit", response_model=list[AuditView])
def audit_log(db: DB, actor: Reader, offset: Annotated[int, Query(ge=0, le=100000)] = 0,
              limit: Annotated[int, Query(ge=1, le=100)] = 50) -> list[AuditView]:
    require_admin(db, actor.account_id)
    return [AuditView(id=e.id, actor_id=e.actor_id, world_id=e.world_id, action=e.action,
                       reason=e.reason, details=e.details, created_at=e.created_at)
            for e in db.scalars(select(AdminAudit).order_by(AdminAudit.created_at.desc(), AdminAudit.id)
                                 .offset(offset).limit(limit))]
