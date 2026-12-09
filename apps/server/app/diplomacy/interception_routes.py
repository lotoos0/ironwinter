from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.diplomacy import interception_dispatch as service
from app.diplomacy import transit_sight
from app.diplomacy.interception_history import InterceptionHistory, history
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix='/api/v1/worlds', tags=['interception'])
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]
Coordinate = Annotated[int, Query(ge=0, le=255)]


@router.get('/{world_id}/formations', response_model=transit_sight.FormationSight)
def formations(world_id: UUID, db: DB, actor: Reader, x: Coordinate | None = None, y: Coordinate | None = None,
               width: Annotated[int, Query(ge=1, le=32)] = 16, height: Annotated[int, Query(ge=1, le=32)] = 16,
               offset: Annotated[int, Query(ge=0, le=100000)] = 0,
               limit: Annotated[int, Query(ge=1, le=50)] = 25) -> transit_sight.FormationSight:
    rate_limit(str(actor.account_id), limit=60, namespace='interception-contacts')
    world = visible_world(db, world_id, actor.account_id, lock=True)
    service.available(db, world, actor.account_id)
    return transit_sight.read(db, world.id, actor.account_id, x=x, y=y, width=width, height=height, offset=offset, limit=limit)


@router.get('/{world_id}/missions/interception-quote', response_model=service.InterceptionQuote)
def quote(world_id: UUID, army_id: UUID, target_mission_id: UUID, x: Coordinate, y: Coordinate,
          patrol_seconds: Annotated[int, Query(ge=0, le=86400)], db: DB, actor: Reader) -> service.InterceptionQuote:
    rate_limit(str(actor.account_id), limit=30, namespace='interception-quotes')
    return service.quote(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id,
        service.InterceptionPlan(army_id=army_id, target_mission_id=target_mission_id, x=x, y=y, patrol_seconds=patrol_seconds))


@router.post('/{world_id}/missions/interception', response_model=CommandResult)
def dispatch(world_id: UUID, body: service.InterceptionCommand, db: DB, actor: Actor,
             key: Annotated[UUID, Header(alias='Idempotency-Key')]) -> CommandResult:
    rate_limit(str(actor.account_id), limit=30, namespace='interception-dispatch')
    return execute_command(db, actor.account_id, key, ['interception', str(world_id), body.model_dump(mode='json')],
        lambda: service.dispatch(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, key, body))


@router.get('/{world_id}/interceptions', response_model=list[InterceptionHistory])
def own_history(world_id: UUID, db: DB, actor: Reader, direction: Literal['outgoing', 'incoming'] = 'outgoing',
                offset: Annotated[int, Query(ge=0, le=100000)] = 0,
                limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[InterceptionHistory]:
    rate_limit(str(actor.account_id), limit=60, namespace='interception-history')
    return history(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id, direction, offset, limit)
