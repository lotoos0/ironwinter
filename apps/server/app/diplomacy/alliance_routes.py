from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.diplomacy.alliance_service import ChangeAlliance, FoundAlliance, command
from app.diplomacy.alliance_views import AllianceView, overview
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import CommandResult
from app.worlds.service import visible_world

router = APIRouter(prefix='/api/v1/worlds/{world_id}/alliances', tags=['alliances'])
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]
Key = Annotated[UUID, Header(alias='Idempotency-Key')]


@router.get('', response_model=AllianceView)
def read_alliance(world_id: UUID, db: DB, actor: Reader,
                  offset: Annotated[int, Query(ge=0, le=100000)] = 0,
                  limit: Annotated[int, Query(ge=1, le=50)] = 25) -> AllianceView:
    rate_limit(str(actor.account_id), limit=60, namespace='alliance-reads')
    return overview(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id, offset, limit)


@router.post('', response_model=CommandResult)
def found_alliance(world_id: UUID, body: FoundAlliance, db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='alliance-commands')
    return command(db, world_id, actor.account_id, key, body)


@router.post('/actions', response_model=CommandResult)
def change_alliance(world_id: UUID, body: ChangeAlliance, db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='alliance-commands')
    return command(db, world_id, actor.account_id, key, body)
