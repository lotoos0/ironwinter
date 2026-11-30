"""Authenticated application operations; callers hold the shared world lock."""
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, own_city, world_clock
from app.content import Catalog
from app.economy.engine import State
from app.economy.persistence import load_state
from app.economy.kernel import project_timeline
from app.market import persistence, shipments
from app.market.models import MarketOffer, MarketOrder
from app.market.rules import MarketRules
from app.market.schemas import BuyOffer, NewOffer, OfferAction, OrderAction
from app.military.service import prepare as prepare_city
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, member, world_catalog


def active(catalog: Catalog) -> MarketRules:
    if catalog.market is None:
        raise HTTPException(409, 'market_not_active')
    return catalog.market


def facility(state: State, rules: MarketRules) -> tuple[int, bool]:
    building = next((b for b in state.buildings if b.kind == rules.facility), None)
    level = building.level if building else 0
    operating = bool(building and state.plan and state.plan.operating_factors.get(building.number, 0) > 0)
    return level, operating


def book_usage(db: Session, world: World, city: City) -> tuple[int, int]:
    offers, goods = db.execute(select(func.count(), func.coalesce(func.sum(MarketOffer.available_milli), 0))
        .where(MarketOffer.world_id == world.id, MarketOffer.seller_account_id == city.account_id,
               MarketOffer.available_milli > 0)).one()
    awaiting = db.scalar(select(func.coalesce(func.sum(MarketOrder.quantity_milli), 0)).where(
        MarketOrder.world_id == world.id, MarketOrder.seller_account_id == city.account_id,
        MarketOrder.phase == 'awaiting_dispatch')) or 0
    return int(offers), int(goods + awaiting)


def orders_used(db: Session, world: World, city: City) -> int:
    # Outstanding money also occupies a contract slot, bounding held credit claims.
    seller = (MarketOrder.seller_account_id == city.account_id) & or_(
        MarketOrder.phase.in_(['awaiting_dispatch', 'transit']),
        MarketOrder.seller_credits_milli > MarketOrder.seller_claimed_milli)
    buyer = (MarketOrder.buyer_account_id == city.account_id) & or_(
        MarketOrder.phase.in_(['awaiting_dispatch', 'transit']),
        MarketOrder.buyer_refund_milli > MarketOrder.buyer_claimed_milli)
    return db.scalar(select(func.count()).select_from(MarketOrder).where(
        MarketOrder.world_id == world.id, or_(seller, buyer))) or 0


def prepare(db: Session, world: World, owner: UUID, body: Command,
            *, require_operating: bool) -> tuple[City, Catalog, datetime, State]:
    # Reject inactive snapshots before settling them, preserving old-world behavior.
    member(db, world.id, owner)
    active(world_catalog(db, world))
    city, catalog, now = prepare_city(db, world, owner, body)
    state = load_state(db, world, city, catalog)
    if require_operating and not facility(state, active(catalog))[1]:
        raise HTTPException(409, 'market_facility_unavailable')
    return city, catalog, now, state


def result(db: Session, world: World, city: City, now: datetime,
           kind: str, identifier: UUID, payload: dict[str, object] | None = None) -> CommandResult:
    clock = world_clock(db, world)
    clock.revision += 1
    notify(db, city, clock, kind, identifier)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
        result=payload or {'entity_id': str(identifier)})


def create(db: Session, world: World, owner: UUID, body: NewOffer) -> CommandResult:
    city, catalog, now, state = prepare(db, world, owner, body, require_operating=True)
    rules = active(catalog)
    level, _ = facility(state, rules)
    count, goods = book_usage(db, world, city)
    if count >= min(rules.maximum_offers, level * rules.offers_per_level):
        raise HTTPException(409, 'market_offer_limit')
    if goods + body.quantity_milli > rules.goods_per_level * level * catalog.quantity_scale:
        raise HTTPException(409, 'market_goods_capacity')
    identifier = uuid4()
    persistence.create_offer(db, world, city, catalog, identifier, body.resource,
        body.quantity_milli, body.unit_price_milli, state.time_us)
    return result(db, world, city, now, 'market_offer_created', identifier, {'offer_id': str(identifier)})


def buy(db: Session, world: World, owner: UUID, body: BuyOffer) -> CommandResult:
    city, catalog, now, state = prepare(db, world, owner, body, require_operating=True)
    rules = active(catalog)
    offer = db.scalar(select(MarketOffer).where(MarketOffer.id == body.offer_id,
        MarketOffer.world_id == world.id, MarketOffer.catalog_id == world.catalog_id))
    if offer is None:
        raise HTTPException(404, 'market_offer_not_found')
    seller = db.get(City, offer.seller_city_id)
    if seller is None:
        raise RuntimeError('Market seller missing')
    if any(orders_used(db, world, party) >= rules.maximum_orders for party in [city, seller]):
        raise HTTPException(409, 'market_order_limit')
    identifier = uuid4()
    order = persistence.reserve_order(db, world, city, catalog, offer, identifier,
                                       body.quantity_milli, state.time_us)
    response = result(db, world, city, now, 'market_order_reserved', identifier,
                       {'order_id': str(identifier), 'payment_milli': order.payment_milli})
    notify(db, seller, world_clock(db, world), 'market_order_reserved', identifier)
    return response


def close(db: Session, world: World, owner: UUID, body: OfferAction) -> CommandResult:
    city, catalog, now, state = prepare(db, world, owner, body, require_operating=False)
    row = persistence.own_offer(db, world, city, body.offer_id)
    row.is_open = False
    amount = persistence.withdraw_goods(db, world, city, catalog, row, state.time_us)
    return result(db, world, city, now, 'market_offer_closed', row.id,
                  {'offer_id': str(row.id), 'withdrawn_milli': amount, 'remaining_milli': row.available_milli})


def withdraw(db: Session, world: World, owner: UUID, body: OfferAction) -> CommandResult:
    city, catalog, now, state = prepare(db, world, owner, body, require_operating=False)
    row = persistence.own_offer(db, world, city, body.offer_id)
    amount = persistence.withdraw_goods(db, world, city, catalog, row, state.time_us)
    return result(db, world, city, now, 'market_goods_withdrawn', row.id,
                  {'offer_id': str(row.id), 'withdrawn_milli': amount, 'remaining_milli': row.available_milli})


def cancel(db: Session, world: World, owner: UUID, body: OrderAction) -> CommandResult:
    city, _, now, state = prepare(db, world, owner, body, require_operating=False)
    row = persistence.own_order(db, world, city, body.order_id)
    persistence.cancel_order(db, world, city, row, state.time_us)
    response = result(db, world, city, now, 'market_order_cancelled', row.id)
    other_id = row.buyer_city_id if owner == row.seller_account_id else row.seller_city_id
    other = db.get(City, other_id)
    if other:
        notify(db, other, world_clock(db, world), 'market_order_cancelled', row.id)
    return response


def claim(db: Session, world: World, owner: UUID, body: OrderAction) -> CommandResult:
    city, catalog, now, state = prepare(db, world, owner, body, require_operating=False)
    row = persistence.own_order(db, world, city, body.order_id)
    if row.phase not in {'settled', 'cancelled'}:
        raise HTTPException(409, 'market_payment_pending')
    amount = persistence.claim_payment(db, world, city, catalog, row, state.time_us)
    return result(db, world, city, now, 'market_payment_claimed', row.id,
                  {'order_id': str(row.id), 'claimed_milli': amount})


def dispatch(db: Session, world: World, owner: UUID, key: UUID, body: shipments.DispatchTrade) -> CommandResult:
    city, catalog, now, _ = prepare(db, world, owner, body, require_operating=True)
    return shipments.dispatch_prepared(db, world, city, catalog, now, key, body)


def quote(db: Session, world: World, owner: UUID, body: shipments.DispatchTrade) -> shipments.TradeQuote:
    member(db, world.id, owner)
    city, catalog = own_city(db, world.id, owner), world_catalog(db, world)
    rules = active(catalog)
    at = game_time(world_clock(db, world), datetime.now(UTC))
    state, _, trace = project_timeline(db, world, city, catalog, at)
    if state.time_us < at or trace.pending_events:
        raise HTTPException(409, 'catchup_pending')
    if not facility(state, rules)[1]:
        raise HTTPException(409, 'market_facility_unavailable')
    return shipments.quote(db, world, owner, body)
