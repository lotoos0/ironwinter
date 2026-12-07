from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.commanders import service, release
from app.commanders.schemas import AcquireCommander, ChangeCommander, CommandersView, CraftEquipment
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix="/api/v1/worlds", tags=["commanders"])
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


@router.get('/{world_id}/commanders/captures', response_model=list[release.CaptureView])
def capture_history(world_id: UUID, db: DB, actor: Reader, direction: Literal['owned', 'held'] = 'owned',
                    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
                    limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[release.CaptureView]:
    rate_limit(str(actor.account_id), limit=60, namespace='capture-history')
    return release.listing(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id,
        direction, offset, limit)


@router.post('/{world_id}/commanders/captures/resolve', response_model=CommandResult)
def resolve_capture(world_id: UUID, body: release.ResolveCapture, db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=30, namespace='capture-resolution')
    return execute_command(db, actor.account_id, key, ['capture-resolve', str(world_id), body.model_dump(mode='json')],
        lambda: release.resolve(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, key, body))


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
