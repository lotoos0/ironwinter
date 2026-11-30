from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.logistics import application, permissions
from app.exploration.schemas import Contact
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix='/api/v1/worlds', tags=['rail'])
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]


@router.get('/{world_id}/rail', response_model=application.RailOverview)
def rail_overview(world_id: UUID, db: DB, actor: Reader) -> application.RailOverview:
    return application.overview(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id)


@router.get('/{world_id}/rail/contacts', response_model=list[Contact])
def rail_contacts(world_id: UUID, db: DB, actor: Reader,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[Contact]:
    return application.contacts(db, visible_world(db, world_id, actor.account_id, lock=False),
                                actor.account_id, offset, limit)


@router.post('/{world_id}/rail/build-quote', response_model=application.RailQuote)
def build_quote(world_id: UUID, body: application.BuildRail, db: DB, actor: Actor) -> application.RailQuote:
    rate_limit(str(actor.account_id), limit=60, namespace='rail-quotes')
    return application.quote(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id, body)


@router.post('/{world_id}/rail/repair-quote', response_model=application.RailQuote)
def repair_quote(world_id: UUID, body: application.RepairRail, db: DB, actor: Actor) -> application.RailQuote:
    rate_limit(str(actor.account_id), limit=60, namespace='rail-quotes')
    return application.quote(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id, body)


@router.get('/{world_id}/rail/history', response_model=list[application.RailJobView])
def rail_history(world_id: UUID, db: DB, actor: Reader,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[application.RailJobView]:
    return application.history(db, visible_world(db, world_id, actor.account_id, lock=False),
                               actor.account_id, offset, limit)


@router.get('/{world_id}/rail/tracks', response_model=list[application.TrackView])
def rail_tracks(world_id: UUID, db: DB, actor: Reader, scope: Literal['own', 'network'] = 'own',
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        limit: Annotated[int, Query(ge=1, le=200)] = 100) -> list[application.TrackView]:
    return application.tracks(db, visible_world(db, world_id, actor.account_id, lock=False),
                              actor.account_id, scope, offset, limit)


@router.post('/{world_id}/rail/build', response_model=CommandResult)
def build_rail(world_id: UUID, body: application.BuildRail, db: DB, actor: Actor,
               key: Annotated[UUID, Header(alias='Idempotency-Key')]) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='rail-work')
    return execute_command(db, actor.account_id, key, ['rail-build', str(world_id), body.model_dump(mode='json')],
        lambda: application.command(db, visible_world(db, world_id, actor.account_id, lock=True),
                                    actor.account_id, key, body))


@router.post('/{world_id}/rail/repair', response_model=CommandResult)
def repair_rail(world_id: UUID, body: application.RepairRail, db: DB, actor: Actor,
                key: Annotated[UUID, Header(alias='Idempotency-Key')]) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='rail-work')
    return execute_command(db, actor.account_id, key, ['rail-repair', str(world_id), body.model_dump(mode='json')],
        lambda: application.command(db, visible_world(db, world_id, actor.account_id, lock=True),
                                    actor.account_id, key, body))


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
