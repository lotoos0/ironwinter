from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.diplomacy import attack_waves
from app.diplomacy.alliance_intel import ObservationAddress, ShareObservation, update
from app.diplomacy.alliance_rail import ShareRail, change
from app.diplomacy.alliance_service import ChangeAlliance, FoundAlliance, command
from app.diplomacy.alliance_views import AllianceView, overview
from app.diplomacy.treasury import Transfer, TreasuryView, history, transfer
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix='/api/v1/worlds/{world_id}/alliances', tags=['alliances'])
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]
Key = Annotated[UUID, Header(alias='Idempotency-Key')]


@router.get('/waves')
def wave_status(world_id: UUID, target_city_id: UUID, db: DB, actor: Reader) -> attack_waves.Coordination:
    rate_limit(str(actor.account_id), limit=60, namespace='alliance-reads')
    return attack_waves.overview(db, visible_world(db, world_id, actor.account_id, lock=False),
                                 actor.account_id, target_city_id)


@router.post('/waves')
def send_wave(world_id: UUID, body: attack_waves.WaveCommand, db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=30, namespace='city-attacks')
    return execute_command(db, actor.account_id, key,
        ['alliance-wave', str(world_id), body.model_dump(mode='json')],
        lambda: attack_waves.dispatch(db, visible_world(db, world_id, actor.account_id, lock=True),
                                      actor.account_id, key, body))


@router.post('/rail')
def share_rail(world_id: UUID, body: ShareRail, db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='rail-permissions')
    return execute_command(db, actor.account_id, key,
        ['alliance-rail', str(world_id), body.model_dump(mode='json')],
        lambda: change(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, key, body))


@router.get('/treasury')
def read_treasury(world_id: UUID, db: DB, actor: Reader,
                  before: Annotated[int | None, Query(ge=1, le=9223372036854775807)] = None,
                  limit: Annotated[int, Query(ge=1, le=50)] = 25) -> TreasuryView:
    rate_limit(str(actor.account_id), limit=60, namespace='alliance-reads')
    return history(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id, before, limit)


@router.post('/treasury')
def move_credits(world_id: UUID, body: Transfer, db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='alliance-commands')
    return execute_command(db, actor.account_id, key,
        ['alliance-treasury', str(world_id), body.model_dump(mode='json')],
        lambda: transfer(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, key, body))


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


def report_command(world_id: UUID, body: ObservationAddress, db: DB, actor: Actor, key: Key) -> CommandResult:
    rate_limit(str(actor.account_id), limit=60, namespace='alliance-commands')
    action = 'share' if isinstance(body, ShareObservation) else 'revoke'
    return execute_command(db, actor.account_id, key,
        ['alliance-intel', action, str(world_id), body.model_dump(mode='json')],
        lambda: update(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post('/intel/share', response_model=CommandResult)
def share(world_id: UUID, body: ShareObservation, db: DB, actor: Actor, key: Key) -> CommandResult:
    return report_command(world_id, body, db, actor, key)


@router.post('/intel/revoke', response_model=CommandResult)
def revoke(world_id: UUID, body: ObservationAddress, db: DB, actor: Actor, key: Key) -> CommandResult:
    return report_command(world_id, body, db, actor, key)
