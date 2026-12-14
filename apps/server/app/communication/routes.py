from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.admin.service import require_admin
from app.communication import live, moderation, service
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix='/api/v1/worlds/{world_id}/chat', tags=['chat'])
admin_router = APIRouter(prefix='/api/v1/admin', tags=['game master'])
router.websocket('/live')(live.stream)
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]
Key = Annotated[UUID, Header(alias='Idempotency-Key')]


@router.get('')
def history(world_id: UUID, channel: service.Channel, db: DB, actor: Reader,
            before: UUID | None = None, limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[service.Entry]:
    rate_limit(str(actor.account_id), limit=90, namespace='chat-reads')
    return service.history(db, visible_world(db, world_id, actor.account_id, lock=False),
                           actor.account_id, channel, before, limit)


@router.get('/filters')
def filters(world_id: UUID, db: DB, actor: Reader) -> list[service.FilterView]:
    rate_limit(str(actor.account_id), limit=60, namespace='chat-filters')
    return service.filters(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id)


def command(db: DB, wid: UUID, actor: UUID, key: UUID, body: service.Send | service.Report | service.Filter) -> CommandResult:
    topics: set[str] = set()

    def submit() -> CommandResult:
        # A committed receipt may be recovered even when the new-send quota is
        # exhausted. The authenticated request limit still covers every retry.
        rate_limit(str(actor), limit=20, namespace='chat-' + type(body).__name__)
        result = service.apply(db, visible_world(db, wid, actor, lock=True), actor, body)
        if isinstance(body, service.Send):
            topics.update(live.destinations(db, wid, UUID(result.result['message_id'])))
        return result

    receipt = execute_command(db, actor, key, ['chat', type(body).__name__, str(wid), body.model_dump(mode='json')],
                              submit)
    live.publish(topics)
    return receipt


@router.post('')
def send(world_id: UUID, body: service.Send, db: DB, actor: Actor, key: Key) -> CommandResult:
    return command(db, world_id, actor.account_id, key, body)


@router.post('/filters')
def filter_sender(world_id: UUID, body: service.Filter, db: DB, actor: Actor, key: Key) -> CommandResult:
    return command(db, world_id, actor.account_id, key, body)


@router.post('/reports')
def report(world_id: UUID, body: service.Report, db: DB, actor: Actor, key: Key) -> CommandResult:
    return command(db, world_id, actor.account_id, key, body)


@admin_router.get('/chat/worlds')
def reported_worlds(db: DB, actor: Reader,
                    offset: Annotated[int, Query(ge=0, le=100000)] = 0) -> list[moderation.ReportWorld]:
    rate_limit(str(actor.account_id), limit=60, namespace='chat-moderation')
    return moderation.pending_worlds(db, actor.account_id, offset)


@router.get('/moderation')
def cases(world_id: UUID, db: DB, actor: Reader) -> list[moderation.Case]:
    rate_limit(str(actor.account_id), limit=60, namespace='chat-moderation')
    return moderation.queue(db, world_id, actor.account_id)


@router.post('/moderation')
def review(world_id: UUID, body: moderation.Review, db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='chat-moderation')
    require_admin(db, actor.account_id)
    topics: set[str] = set()

    def submit() -> CommandResult:
        world = visible_world(db, world_id, actor.account_id, lock=True)
        result = moderation.review(db, world, actor.account_id, body)
        if body.decision != 'dismiss':
            topics.update(live.destinations(db, world_id, body.message_id))
        return result

    receipt = execute_command(db, actor.account_id, key,
        ['chat-review', str(world_id), body.model_dump(mode='json')], submit)
    live.publish(topics)
    return receipt
