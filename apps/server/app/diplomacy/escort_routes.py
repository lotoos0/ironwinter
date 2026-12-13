"""Authenticated escort actions through reusable validated services."""
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.diplomacy import escort_dispatch as dispatch_service
from app.diplomacy import escort_permissions as permission_service
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix='/api/v1/worlds', tags=['escort'])
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]
Key = Annotated[UUID, Header(alias='Idempotency-Key')]


@router.get('/{world_id}/escorts/permissions', response_model=list[permission_service.EscortPermissionView])
def permissions(world_id: UUID, db: DB, actor: Reader,
                direction: Literal['incoming', 'outgoing'] = 'outgoing',
                active_only: bool = False,
                offset: Annotated[int, Query(ge=0, le=10000)] = 0,
                limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[permission_service.EscortPermissionView]:
    rate_limit(str(actor.account_id), limit=60, namespace='escort-reads')
    return permission_service.permissions(db, visible_world(db, world_id, actor.account_id, lock=False),
        actor.account_id, direction, offset, limit, active_only=active_only)


@router.post('/{world_id}/escorts/permissions', response_model=CommandResult)
def permission(world_id: UUID, body: permission_service.SetEscortPermission,
               db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='escort-commands')
    return execute_command(db, actor.account_id, key,
        ['escort-consent', str(world_id), body.model_dump(mode='json')],
        lambda: permission_service.set_permission(db, visible_world(db, world_id, actor.account_id, lock=True),
            actor.account_id, key, body))


@router.get('/{world_id}/missions/escort-quote', response_model=dispatch_service.EscortQuote)
def quote(world_id: UUID, army_id: UUID, convoy_mission_id: UUID, expected_permission_id: UUID,
          db: DB, actor: Reader) -> dispatch_service.EscortQuote:
    rate_limit(str(actor.account_id), limit=30, namespace='escort-quotes')
    world = visible_world(db, world_id, actor.account_id, lock=True)
    return dispatch_service.quote(db, world, actor.account_id, army_id, convoy_mission_id, expected_permission_id)


@router.post('/{world_id}/missions/escort', response_model=CommandResult)
def dispatch(world_id: UUID, body: dispatch_service.EscortCommand,
             db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=30, namespace='escort-dispatch')
    return execute_command(db, actor.account_id, key, ['escort', str(world_id), body.model_dump(mode='json')],
        lambda: dispatch_service.dispatch(db, visible_world(db, world_id, actor.account_id, lock=True),
            actor.account_id, key, body))
