from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header

from app.commanders import service
from app.commanders.schemas import AcquireCommander, ChangeCommander, CommandersView, CraftEquipment
from app.models import LoginSession
from app.security import DB, command_session, current_session
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix="/api/v1/worlds", tags=["commanders"])
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


@router.get("/{world_id}/commanders", response_model=CommandersView)
def view(world_id: UUID, db: DB, actor: Reader) -> CommandersView:
    return service.overview(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id)


@router.post("/{world_id}/commanders/acquire", response_model=CommandResult)
def acquire(world_id: UUID, body: AcquireCommander, db: DB, actor: Actor, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["commander_acquire", str(world_id), body.model_dump(mode="json")],
        lambda: service.acquire(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post("/{world_id}/commanders/change", response_model=CommandResult)
def change(world_id: UUID, body: ChangeCommander, db: DB, actor: Actor, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["commander_change", str(world_id), body.model_dump(mode="json")],
        lambda: service.change(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post("/{world_id}/equipment/craft", response_model=CommandResult)
def craft(world_id: UUID, body: CraftEquipment, db: DB, actor: Actor, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["equipment_craft", str(world_id), body.model_dump(mode="json")],
        lambda: service.craft(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))
