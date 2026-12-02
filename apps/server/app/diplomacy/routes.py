from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.diplomacy import supply_permissions as permissions
from app.diplomacy import protection
from app.diplomacy import relations
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix='/api/v1/worlds', tags=['diplomacy'])
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]
Offset = Annotated[int, Query(ge=0, le=100000)]
Limit = Annotated[int, Query(ge=1, le=50)]


@router.get('/{world_id}/diplomacy/relations', response_model=list[relations.RelationView])
def diplomatic_relations(world_id: UUID, db: DB, actor: Reader, offset: Offset = 0,
        limit: Limit = 25, other_city_id: UUID | None = None) -> list[relations.RelationView]:
    rate_limit(str(actor.account_id), limit=60, namespace='diplomacy-reads')
    return relations.overview(db, visible_world(db, world_id, actor.account_id, lock=False),
        actor.account_id, offset, limit, other_city_id)


@router.post('/{world_id}/diplomacy/relations', response_model=CommandResult)
def change_relation(world_id: UUID, body: relations.RelationCommand, db: DB, actor: Actor,
        key: Annotated[UUID, Header(alias='Idempotency-Key')]) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='diplomacy-commands')
    return execute_command(db, actor.account_id, key, ['diplomacy', str(world_id), body.model_dump(mode='json')],
        lambda: relations.command(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, key, body))


@router.get('/{world_id}/diplomacy/protection', response_model=protection.ProtectionView)
def own_protection(world_id: UUID, db: DB, actor: Reader) -> protection.ProtectionView:
    rate_limit(str(actor.account_id), limit=60, namespace='protection-reads')
    return protection.overview(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id)


@router.get('/{world_id}/supply/permissions', response_model=list[permissions.SupplyPermissionView])
def supply_permissions(world_id: UUID, db: DB, actor: Reader,
        direction: Literal['incoming', 'outgoing'] = 'outgoing', offset: Offset = 0,
        limit: Limit = 25) -> list[permissions.SupplyPermissionView]:
    rate_limit(str(actor.account_id), limit=60, namespace='supply-permission-reads')
    return permissions.overview(db, visible_world(db, world_id, actor.account_id, lock=False),
        actor.account_id, direction, offset, limit)


@router.post('/{world_id}/supply/permissions', response_model=CommandResult)
def set_supply_permission(world_id: UUID, body: permissions.SetSupplyPermission, db: DB, actor: Actor,
        key: Annotated[UUID, Header(alias='Idempotency-Key')]) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='supply-permissions')
    return execute_command(db, actor.account_id, key,
        ['supply-permission', str(world_id), body.model_dump(mode='json')],
        lambda: permissions.set_permission(db, visible_world(db, world_id, actor.account_id, lock=True),
            actor.account_id, key, body))


@router.get('/{world_id}/supply/recipients', response_model=list[permissions.SupplyRecipientView])
def supply_recipients(world_id: UUID, db: DB, actor: Reader, offset: Offset = 0,
        limit: Limit = 25) -> list[permissions.SupplyRecipientView]:
    rate_limit(str(actor.account_id), limit=60, namespace='supply-permission-reads')
    return permissions.recipients(db, visible_world(db, world_id, actor.account_id, lock=False),
        actor.account_id, offset, limit)
