"""Authenticated reinforcement actions through reusable validated services."""
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.diplomacy import reinforcement_dispatch as dispatch_service
from app.diplomacy import reinforcement_permissions as permission_service
from app.diplomacy import reinforcement_views
from app.diplomacy.reinforcement_dismissal import dismiss
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix='/api/v1/worlds', tags=['reinforcement'])
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]
Key = Annotated[UUID, Header(alias='Idempotency-Key')]


@router.get('/{world_id}/reinforcements', response_model=list[reinforcement_views.DeploymentView])
def deployments(world_id: UUID, db: DB, actor: Reader,
                direction: Literal['incoming', 'outgoing'] = 'outgoing',
                offset: Annotated[int, Query(ge=0, le=100000)] = 0,
                limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[reinforcement_views.DeploymentView]:
    rate_limit(str(actor.account_id), limit=60, namespace='reinforcement-reads')
    return reinforcement_views.deployments(db, visible_world(db, world_id, actor.account_id, lock=False),
        actor.account_id, direction, offset, limit)


@router.get('/{world_id}/reinforcements/permissions', response_model=list[reinforcement_views.PermissionView])
def permissions(world_id: UUID, db: DB, actor: Reader,
                direction: Literal['incoming', 'outgoing'] = 'outgoing',
                offset: Annotated[int, Query(ge=0, le=100000)] = 0,
                limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[reinforcement_views.PermissionView]:
    rate_limit(str(actor.account_id), limit=60, namespace='reinforcement-reads')
    return reinforcement_views.permissions(db, visible_world(db, world_id, actor.account_id, lock=False),
        actor.account_id, direction, offset, limit)


@router.post('/{world_id}/reinforcements/permissions', response_model=CommandResult)
def permission(world_id: UUID, body: permission_service.SetReinforcementPermission,
               db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='reinforcement-commands')
    return execute_command(db, actor.account_id, key,
        ['reinforcement-consent', str(world_id), body.model_dump(mode='json')],
        lambda: permission_service.set_permission(db, visible_world(db, world_id, actor.account_id, lock=True),
            actor.account_id, key, body))


@router.get('/{world_id}/missions/reinforcement-quote', response_model=dispatch_service.ReinforcementQuote)
def quote(world_id: UUID, army_id: UUID, recipient_city_id: UUID, expected_permission_id: UUID,
          station_seconds: Annotated[int, Query(ge=0, le=86400)], db: DB, actor: Reader) -> dispatch_service.ReinforcementQuote:
    rate_limit(str(actor.account_id), limit=30, namespace='reinforcement-quotes')
    world = visible_world(db, world_id, actor.account_id, lock=True)
    return dispatch_service.quote(db, world, actor.account_id, dispatch_service.ReinforcementCommand(
        army_id=army_id, recipient_city_id=recipient_city_id, expected_permission_id=expected_permission_id,
        station_seconds=station_seconds, confirm_risk=False))


@router.post('/{world_id}/missions/reinforcement', response_model=CommandResult)
def dispatch(world_id: UUID, body: dispatch_service.ReinforcementCommand,
             db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=30, namespace='reinforcement-dispatch')
    return execute_command(db, actor.account_id, key, ['reinforcement', str(world_id), body.model_dump(mode='json')],
        lambda: dispatch_service.dispatch(db, visible_world(db, world_id, actor.account_id, lock=True),
            actor.account_id, key, body))


@router.post('/{world_id}/reinforcements/{mission_id}/dismiss', response_model=CommandResult)
def dismissal(world_id: UUID, mission_id: UUID, body: Command, db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=30, namespace='reinforcement-dismissal')
    return execute_command(db, actor.account_id, key, ['dismiss', str(world_id), str(mission_id), body.model_dump(mode='json')],
        lambda: dismiss(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, mission_id, body))
