from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.logistics import permissions
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix='/api/v1/worlds', tags=['rail'])
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]


@router.get('/{world_id}/rail/permissions', response_model=list[permissions.RailPermissionView])
def rail_permissions(world_id: UUID, db: DB, actor: Reader,
        direction: permissions.Direction = 'outgoing', offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[permissions.RailPermissionView]:
    return permissions.overview(db, visible_world(db, world_id, actor.account_id, lock=False),
                                 actor.account_id, direction, offset, limit)


@router.post('/{world_id}/rail/permissions', response_model=CommandResult)
def set_rail_permission(world_id: UUID, body: permissions.SetRailPermission, db: DB, actor: Actor,
                        key: Annotated[UUID, Header(alias='Idempotency-Key')]) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='rail-permissions')
    return execute_command(db, actor.account_id, key, ['rail-permission', str(world_id), body.model_dump(mode='json')],
        lambda: permissions.set_permission(db, visible_world(db, world_id, actor.account_id, lock=True),
                                           actor.account_id, key, body))
