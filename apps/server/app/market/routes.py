from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.market import service, shipments, views
from app.market.schemas import BuyOffer, MarketView, NewOffer, OfferAction, OrderAction, Resource
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(prefix='/api/v1/worlds', tags=['market'])
Reader = Annotated[LoginSession, Depends(current_session)]
Actor = Annotated[LoginSession, Depends(command_session)]
Key = Annotated[UUID, Header(alias='Idempotency-Key')]
Offset = Annotated[int, Query(ge=0, le=100000)]


@router.get('/{world_id}/market', response_model=MarketView)
def market(world_id: UUID, db: DB, actor: Reader, resource: Resource | None = None,
           book_offset: Offset = 0, offer_offset: Offset = 0, order_offset: Offset = 0,
           limit: Annotated[int, Query(ge=1, le=50)] = 25) -> MarketView:
    return views.overview(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id,
                          resource, book_offset, offer_offset, order_offset, limit)


@router.get('/{world_id}/market/shipment-quote', response_model=shipments.TradeQuote)
def shipment_quote(world_id: UUID, order_id: UUID, army_id: UUID, db: DB, actor: Reader) -> shipments.TradeQuote:
    rate_limit(str(actor.account_id), limit=30, namespace='market-quote')
    return service.quote(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id,
                          shipments.DispatchTrade(order_id=order_id, army_id=army_id))


@router.post('/{world_id}/market/offers', response_model=CommandResult)
def create_offer(world_id: UUID, body: NewOffer, db: DB, actor: Actor, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ['market-create', str(world_id), body.model_dump(mode='json')],
        lambda: service.create(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post('/{world_id}/market/buy', response_model=CommandResult)
def buy(world_id: UUID, body: BuyOffer, db: DB, actor: Actor, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ['market-buy', str(world_id), body.model_dump(mode='json')],
        lambda: service.buy(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post('/{world_id}/market/offers/close', response_model=CommandResult)
def close_offer(world_id: UUID, body: OfferAction, db: DB, actor: Actor, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ['market-close', str(world_id), body.model_dump(mode='json')],
        lambda: service.close(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post('/{world_id}/market/offers/withdraw', response_model=CommandResult)
def withdraw_goods(world_id: UUID, body: OfferAction, db: DB, actor: Actor, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ['market-withdraw', str(world_id), body.model_dump(mode='json')],
        lambda: service.withdraw(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post('/{world_id}/market/orders/cancel', response_model=CommandResult)
def cancel_order(world_id: UUID, body: OrderAction, db: DB, actor: Actor, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ['market-cancel', str(world_id), body.model_dump(mode='json')],
        lambda: service.cancel(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post('/{world_id}/market/orders/claim', response_model=CommandResult)
def claim_payment(world_id: UUID, body: OrderAction, db: DB, actor: Actor, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ['market-claim', str(world_id), body.model_dump(mode='json')],
        lambda: service.claim(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post('/{world_id}/market/dispatch', response_model=CommandResult)
def dispatch(world_id: UUID, body: shipments.DispatchTrade, db: DB, actor: Actor, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ['market-dispatch', str(world_id), body.model_dump(mode='json')],
        lambda: service.dispatch(db, visible_world(db, world_id, actor.account_id, lock=True),
                                  actor.account_id, key, body))
