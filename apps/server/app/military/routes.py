from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header

from app.military.schemas import CreateArmy, DemobilizeUnits, MilitaryView, RecruitCommand, TransferUnits
from app.military.service import create_army, demobilize, overview, recruit, transfer
from app.models import LoginSession
from app.security import DB, command_session, current_session
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix="/api/v1/worlds", tags=["military"])
Reader = Annotated[LoginSession, Depends(current_session)]
Commander = Annotated[LoginSession, Depends(command_session)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


@router.get("/{world_id}/military", response_model=MilitaryView)
def view(world_id: UUID, db: DB, actor: Reader) -> MilitaryView:
    return overview(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id)


@router.post("/{world_id}/military/recruit", response_model=CommandResult)
def recruitment(world_id: UUID, body: RecruitCommand, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["recruit", str(world_id), body.model_dump()],
                            lambda: recruit(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post("/{world_id}/armies", response_model=CommandResult)
def army(world_id: UUID, body: CreateArmy, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["create_army", str(world_id), body.model_dump()],
                            lambda: create_army(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post("/{world_id}/armies/transfer", response_model=CommandResult)
def move(world_id: UUID, body: TransferUnits, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["transfer_units", str(world_id), body.model_dump(mode="json")],
                            lambda: transfer(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, key, body))


@router.post("/{world_id}/armies/demobilize", response_model=CommandResult)
def release(world_id: UUID, body: DemobilizeUnits, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["demobilize_units", str(world_id), body.model_dump(mode="json")],
                            lambda: demobilize(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, key, body))
