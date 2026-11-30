"""Trade reservations in the caller's world transaction, after city settlement.

Validated application services authorize commands; these primitives never open
their own transaction, accept client balances or advance another city's clock.
"""
from typing import Literal
from uuid import UUID, uuid5

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.content import Catalog, RESOURCE_IDS
from app.economy.engine import INVENTORY_DENOMINATOR as Q, State, Trace, change_stock
from app.economy.kernel import replan_city
from app.economy.persistence import load_state, save_state
from app.exploration.missions import Mission
from app.market import escrow
from app.market.models import MarketOffer, MarketOrder
from app.worlds.models import World


def own_offer(db: Session, world: World, city: City, identifier: UUID) -> MarketOffer:
    row = db.scalar(select(MarketOffer).where(MarketOffer.id == identifier,
        MarketOffer.world_id == world.id, MarketOffer.catalog_id == world.catalog_id,
        MarketOffer.seller_city_id == city.id, MarketOffer.seller_account_id == city.account_id))
    if row is None:
        raise HTTPException(404, 'market_offer_not_found')
    return row


def own_order(db: Session, world: World, city: City, identifier: UUID) -> MarketOrder:
    row = db.scalar(select(MarketOrder).where(MarketOrder.id == identifier,
        MarketOrder.world_id == world.id, MarketOrder.catalog_id == world.catalog_id,
        or_((MarketOrder.seller_city_id == city.id) & (MarketOrder.seller_account_id == city.account_id),
            (MarketOrder.buyer_city_id == city.id) & (MarketOrder.buyer_account_id == city.account_id))))
    if row is None:
        raise HTTPException(404, 'market_order_not_found')
    return row


def state_at(db: Session, world: World, city: City, catalog: Catalog, game_us: int) -> State:
    if city.world_id != world.id:
        raise ValueError('Trade city cannot cross worlds')
    state = load_state(db, world, city, catalog)
    if type(game_us) is not int or game_us != state.time_us:
        raise ValueError('Trade requires the exact settled city timestamp')
    return state


def debit(db: Session, world: World, city: City, catalog: Catalog, resource: str, amount: int,
          identifier: UUID, game_us: int, reason: str) -> None:
    state = state_at(db, world, city, catalog, game_us)
    if resource not in RESOURCE_IDS or type(amount) is not int or amount <= 0:
        raise ValueError('Invalid market debit')
    # The free stock excludes fuel/food already held in an operating budget.
    if state.stocks[resource] // Q < amount:
        raise HTTPException(409, 'insufficient_resources')
    trace = Trace()
    change_stock(state, resource, -amount * Q, reason, trace)
    save_state(db, world, city, catalog, state, trace, identifier)
    replan_city(db, world, city, catalog)


def create_offer(db: Session, world: World, city: City, catalog: Catalog, identifier: UUID,
                 resource: str, quantity_milli: int, unit_price_milli: int, game_us: int) -> MarketOffer:
    if resource not in RESOURCE_IDS or resource == 'credits':
        raise ValueError('Invalid market resource')
    escrow.quote(quantity_milli, unit_price_milli)
    debit(db, world, city, catalog, resource, quantity_milli, identifier, game_us, 'market_goods_reserved')
    row = MarketOffer(id=identifier, world_id=world.id, catalog_id=world.catalog_id,
        seller_city_id=city.id, seller_account_id=city.account_id, resource=resource,
        quantity_milli=quantity_milli, available_milli=quantity_milli, unit_price_milli=unit_price_milli,
        created_us=game_us)
    db.add(row)
    db.flush()
    return row


def reserve_order(db: Session, world: World, buyer: City, catalog: Catalog, offer: MarketOffer,
                  identifier: UUID, quantity_milli: int, game_us: int) -> MarketOrder:
    if (offer.world_id != world.id or offer.catalog_id != world.catalog_id
            or buyer.world_id != world.id or buyer.account_id == offer.seller_account_id):
        raise HTTPException(404, 'market_offer_not_found')
    payment = escrow.quote(quantity_milli, offer.unit_price_milli)
    if not offer.is_open or quantity_milli > offer.available_milli:
        raise HTTPException(409, 'market_offer_unavailable')
    debit(db, world, buyer, catalog, 'credits', payment, identifier, game_us, 'market_payment_reserved')
    offer.available_milli -= quantity_milli
    offer.allocated_milli += quantity_milli
    row = MarketOrder(id=identifier, world_id=world.id, catalog_id=world.catalog_id, offer_id=offer.id,
        seller_city_id=offer.seller_city_id, seller_account_id=offer.seller_account_id,
        buyer_city_id=buyer.id, buyer_account_id=buyer.account_id, resource=offer.resource,
        unit_price_milli=offer.unit_price_milli, quantity_milli=quantity_milli,
        payment_milli=payment, created_us=game_us)
    db.add(row)
    db.flush()
    return row


def load(row: MarketOrder) -> escrow.Escrow:
    record = None
    if row.settlement_event is not None:
        if row.settled_us is None:
            raise ValueError('Settlement has no timestamp')
        record = escrow.Settlement(row.settlement_event, row.settled_us,
            escrow.Delivery(row.quantity_milli, row.arrival_carried_milli, row.delivered_milli),
            row.seller_credits_milli, row.buyer_refund_milli)
    return escrow.Escrow(row.quantity_milli, row.payment_milli, row.created_us, record,
                         row.seller_claimed_milli, row.buyer_claimed_milli)


def save(row: MarketOrder, state: escrow.Escrow) -> None:
    if (state.quantity_milli, state.payment_milli, state.created_us) != (
            row.quantity_milli, row.payment_milli, row.created_us):
        raise ValueError('Escrow terms cannot change')
    previous = load(row)
    if previous.settlement is not None and state.settlement != previous.settlement:
        raise ValueError('A recorded trade settlement cannot change')
    if (state.seller_claimed_milli < previous.seller_claimed_milli
            or state.buyer_claimed_milli < previous.buyer_claimed_milli):
        raise ValueError('Trade claims cannot be rewound')
    record = state.settlement
    if record is not None:
        row.settlement_event, row.settled_us = record.receipt, record.game_us
        row.arrival_carried_milli, row.delivered_milli = record.delivery.carried_milli, record.delivery.accepted_milli
        row.seller_credits_milli, row.buyer_refund_milli = record.seller_credits_milli, record.buyer_refund_milli
    row.seller_claimed_milli, row.buyer_claimed_milli = state.seller_claimed_milli, state.buyer_claimed_milli


def cancel_order(db: Session, world: World, actor_city: City, row: MarketOrder, game_us: int) -> bool:
    row = own_order(db, world, actor_city, row.id)
    if row.phase == 'cancelled':
        return False
    if row.phase != 'awaiting_dispatch':
        raise HTTPException(409, 'market_order_in_transit')
    offer = db.get(MarketOffer, row.offer_id)
    if offer is None:
        raise RuntimeError('Trade offer missing')
    state, changed = escrow.finalize(load(row), escrow.Delivery(row.quantity_milli, row.quantity_milli, 0),
        uuid5(row.id, 'market-cancel'), game_us)
    if not changed:
        return False
    offer.available_milli += row.quantity_milli
    offer.allocated_milli -= row.quantity_milli
    row.phase = 'cancelled'
    save(row, state)
    db.flush()
    return True


def attach_shipment(db: Session, row: MarketOrder, mission: Mission, game_us: int) -> None:
    if (row.phase != 'awaiting_dispatch' or type(game_us) is not int or game_us < row.created_us
            or (mission.world_id, mission.city_id, mission.account_id, mission.catalog_id, mission.kind)
            != (row.world_id, row.seller_city_id, row.seller_account_id, row.catalog_id, 'market_delivery')
            or mission.started_us != game_us or mission.loot != {row.resource: row.quantity_milli}):
        raise ValueError('Invalid physical trade shipment')
    row.mission_id, row.dispatched_us, row.phase = mission.id, game_us, 'transit'
    db.flush()


def finalize_order(db: Session, row: MarketOrder, delivery: escrow.Delivery,
                   receipt: UUID, game_us: int) -> bool:
    if row.phase not in {'transit', 'settled'}:
        raise ValueError('Trade has no active delivery')
    state, changed = escrow.finalize(load(row), delivery, receipt, game_us)
    if changed:
        row.phase = 'settled'
        save(row, state)
        db.flush()
    return changed


def claim_payment(db: Session, world: World, city: City, catalog: Catalog,
                  row: MarketOrder, game_us: int) -> int:
    row = own_order(db, world, city, row.id)
    beneficiary: Literal['seller', 'buyer'] = 'seller' if city.account_id == row.seller_account_id else 'buyer'
    state = state_at(db, world, city, catalog, game_us)
    assert state.plan is not None
    room = min(escrow.MAX_PAYMENT, max(0, state.plan.capacities['credits'] - state.total('credits')) // Q)
    new_escrow, amount = escrow.claim(load(row), beneficiary, room)
    if amount:
        trace = Trace()
        change_stock(state, 'credits', amount * Q,
                     'market_sale_claim' if beneficiary == 'seller' else 'market_refund_claim', trace)
        save(row, new_escrow)
        save_state(db, world, city, catalog, state, trace, row.id)
        replan_city(db, world, city, catalog)
        db.flush()
    return amount


def withdraw_goods(db: Session, world: World, city: City, catalog: Catalog,
                   row: MarketOffer, game_us: int) -> int:
    row = own_offer(db, world, city, row.id)
    if row.is_open:
        raise HTTPException(409, 'market_offer_open')
    state = state_at(db, world, city, catalog, game_us)
    assert state.plan is not None
    amount = min(row.available_milli, max(0, state.plan.capacities[row.resource] - state.total(row.resource)) // Q)
    if amount:
        trace = Trace()
        change_stock(state, row.resource, amount * Q, 'market_goods_withdrawn', trace)
        row.available_milli -= amount
        row.withdrawn_milli += amount
        save_state(db, world, city, catalog, state, trace, row.id)
        replan_city(db, world, city, catalog)
        db.flush()
    return amount
