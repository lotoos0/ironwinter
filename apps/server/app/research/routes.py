from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header

from app.models import LoginSession
from app.research.schemas import ResearchView, StartResearch
from app.research.service import overview, start
from app.security import DB, command_session, current_session
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix="/api/v1/worlds", tags=["research"])


@router.get("/{world_id}/research", response_model=ResearchView)
def view(world_id: UUID, db: DB, actor: Annotated[LoginSession, Depends(current_session)]) -> ResearchView:
    return overview(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id)


@router.post("/{world_id}/research", response_model=CommandResult)
def begin(world_id: UUID, body: StartResearch, db: DB,
          actor: Annotated[LoginSession, Depends(command_session)],
          key: Annotated[UUID, Header(alias="Idempotency-Key")]) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["research", str(world_id), body.model_dump()],
        lambda: start(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))
