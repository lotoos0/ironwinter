from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.diplomacy import attacks
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix='/api/v1/worlds', tags=['city-combat'])
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]


@router.get('/{world_id}/missions/city-attack-quote', response_model=attacks.AttackQuote)
def quote(world_id: UUID, army_id: UUID, target_city_id: UUID, db: DB, actor: Reader) -> attacks.AttackQuote:
    rate_limit(str(actor.account_id), limit=30, namespace='city-attack-quotes')
    return attacks.quote(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id, army_id, target_city_id)


@router.post('/{world_id}/missions/city-attack', response_model=CommandResult)
def dispatch(world_id: UUID, body: attacks.AttackCommand, db: DB, actor: Actor,
             key: Annotated[UUID, Header(alias='Idempotency-Key')]) -> CommandResult:
    rate_limit(str(actor.account_id), limit=30, namespace='city-attacks')
    return execute_command(db, actor.account_id, key, ['city-attack', str(world_id), body.model_dump(mode='json')],
        lambda: attacks.dispatch(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, key, body))


@router.get('/{world_id}/city-attacks', response_model=list[attacks.AttackView])
def history(world_id: UUID, db: DB, actor: Reader, direction: Literal['outgoing', 'incoming'] = 'outgoing',
            offset: Annotated[int, Query(ge=0, le=100000)] = 0,
            limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[attacks.AttackView]:
    rate_limit(str(actor.account_id), limit=60, namespace='city-attack-reads')
    return attacks.history(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id, direction, offset, limit)
