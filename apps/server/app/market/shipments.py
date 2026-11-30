"""Seller-owned physical trade on the existing world-ordered mission timeline."""
from datetime import UTC, datetime
from uuid import UUID, uuid5

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, own_city, world_clock
from app.combat.snapshot import fingerprint
from app.content import Catalog
from app.economy.engine import INVENTORY_DENOMINATOR as Q, Trace, change_stock
from app.economy.kernel import replan_city, settle_economy_timeline
from app.economy.persistence import load_state, save_state
from app.exploration.mission_queue import decode, plan_adapter
from app.exploration.mission_schemas import DispatchScout, MissionQuote
from app.exploration.mission_service import quoted_plan
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.schemas import Position
from app.exploration.travel import TravelPlan, initial_supplies
from app.market import escrow, persistence
from app.market.models import MarketOrder
from app.military.service import own_army, prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, member, world_catalog


class DispatchTrade(Command):
    order_id: UUID
    army_id: UUID


class TradeQuote(MissionQuote):
    order_id: UUID
    resource: str
    quantity_milli: int
    payment_milli: int


def buyer_city(db: Session, world: World, order: MarketOrder) -> City:
    city = db.get(City, order.buyer_city_id)
    if city is None or (city.world_id, city.account_id) != (world.id, order.buyer_account_id):
        raise RuntimeError('Trade receiver ownership mismatch')
    return city


def planned(db: Session, world: World, seller: City, catalog: Catalog,
            body: DispatchTrade, at_us: int) -> tuple[MarketOrder, TravelPlan]:
    # Cross-city arrivals depend on the shared event barrier introduced by PvE.
    if catalog.npc is None:
        raise HTTPException(409, 'market_not_active')
    order = persistence.own_order(db, world, seller, body.order_id)
    if order.seller_account_id != seller.account_id:
        raise HTTPException(404, 'market_order_not_found')
    if order.phase != 'awaiting_dispatch':
        raise HTTPException(409, 'market_order_not_dispatchable')
    receiver = buyer_city(db, world, order)
    position = db.get(CityPosition, (world.id, receiver.id))
    if position is None:
        raise RuntimeError('Trade city has no destination')
    plan = quoted_plan(db, world, seller, catalog,
        DispatchScout(army_id=body.army_id, x=position.x, y=position.y), at_us)
    if order.quantity_milli + sum(plan.costs.values()) > plan.cargo_milli:
        raise HTTPException(409, 'mission_cargo_capacity')
    return order, plan


def quote(db: Session, world: World, owner: UUID, body: DispatchTrade) -> TradeQuote:
    member(db, world.id, owner)
    seller, catalog = own_city(db, world.id, owner), world_catalog(db, world)
    at_us = game_time(world_clock(db, world), datetime.now(UTC))
    order, plan = planned(db, world, seller, catalog, body, at_us)
    target = plan.points[plan.turn_index]
    return TradeQuote(order_id=order.id, army_id=body.army_id, resource=order.resource,
        quantity_milli=order.quantity_milli, payment_milli=order.payment_milli,
        target=Position(x=target[0], y=target[1]), duration_us=plan.duration_us,
        outward_us=sum(plan.durations_us[:plan.turn_index]), cost=plan.costs,
        cargo_milli=plan.cargo_milli, vision=plan.vision, speed=plan.speed, modifiers=plan.modifiers)


def dispatch(db: Session, world: World, owner: UUID, key: UUID, body: DispatchTrade) -> CommandResult:
    seller, catalog, now = prepare(db, world, owner, body)
    return dispatch_prepared(db, world, seller, catalog, now, key, body)


def dispatch_prepared(db: Session, world: World, seller: City, catalog: Catalog,
                      now: datetime, key: UUID, body: DispatchTrade) -> CommandResult:
    """Fulfill after the caller's authorized city/facility preparation, once."""
    owner = seller.account_id
    clock = world_clock(db, world)
    started = game_time(clock, now)
    order, plan = planned(db, world, seller, catalog, body, started)
    army = own_army(db, seller, body.army_id)
    army.status = 'deployed'
    db.flush()
    state = replan_city(db, world, seller, catalog)
    assert state.plan is not None
    protected = max(0, state.plan.food_need * state.reserve_hours * state.speed * Q
                    - state.plan.buffers['food'].remaining)
    if state.stocks['food'] - protected < plan.costs['food'] * Q:
        raise HTTPException(409, 'mission_insufficient_supplies')
    identifier = uuid5(world.id, 'market-delivery:' + str(owner) + ':' + str(key))
    # Goods have already been removed from seller stocks into the order escrow.
    # Only the actual carried food/fuel is debited here.
    for resource, amount in plan.costs.items():
        if amount:
            persistence.debit(db, world, seller, catalog, resource, amount, identifier,
                              started, 'market_convoy_supplies')
    payload = plan_adapter.dump_python(plan, mode='json')
    mission = Mission(id=identifier, world_id=world.id, city_id=seller.id, account_id=owner,
        army_id=army.id, catalog_id=world.catalog_id, kind='market_delivery', status='outbound',
        started_us=started, settled_us=started, due_us=started + plan.durations_us[0], step=0,
        plan=payload, plan_hash=fingerprint(payload), supplies=initial_supplies(plan), returned={},
        loot={order.resource: order.quantity_milli}, cargo_reason='market_cargo_return')
    from app.logistics.routing import stamp
    mission.operation = stamp(db, world, seller, catalog, plan, mission.plan_hash, started)
    db.add(mission)
    db.flush()
    persistence.attach_shipment(db, order, mission, started)
    replan_city(db, world, seller, catalog)
    clock.revision += 1
    notify(db, seller, clock, 'market_convoy_dispatched', order.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
                         result={'mission_id': str(identifier), 'order_id': str(order.id)})


def contract(db: Session, world: World, mission: Mission) -> MarketOrder:
    order = db.scalar(select(MarketOrder).where(MarketOrder.world_id == world.id,
        MarketOrder.catalog_id == world.catalog_id, MarketOrder.mission_id == mission.id,
        MarketOrder.seller_city_id == mission.city_id, MarketOrder.seller_account_id == mission.account_id))
    if order is None or mission.kind != 'market_delivery':
        raise RuntimeError('Trade convoy has no matching contract')
    return order


def settle_destination(db: Session, world: World, catalog: Catalog,
                       mission: Mission, *, max_segments: int) -> bool:
    """Catch up the receiver BEFORE consuming/advancing the exact arrival step."""
    if (mission.kind != 'market_delivery' or mission.status != 'outbound'
            or mission.recall_requested_us is not None or mission.step + 1 != decode(mission).turn_index):
        return False
    receiver = buyer_city(db, world, contract(db, world, mission))
    state, _ = settle_economy_timeline(db, world, receiver, catalog, mission.due_us,
                                      max_segments=max_segments)
    return state.time_us < mission.due_us


def announce(db: Session, world: World, seller: City, receiver: City, order: MarketOrder) -> None:
    clock = world_clock(db, world)
    clock.revision += 1
    for city in [seller, receiver]:
        notify(db, city, clock, 'market_order_settled', order.id)


def carried(mission: Mission, order: MarketOrder) -> int:
    if (set(mission.loot) - {order.resource}
            or any(type(value) is not int or value < 0 for value in mission.loot.values())):
        raise RuntimeError('Invalid contract cargo')
    amount = mission.loot.get(order.resource, 0)
    if amount > order.quantity_milli:
        raise RuntimeError('Trade cargo exceeds reserved goods')
    return amount


def arrive(db: Session, world: World, seller: City, catalog: Catalog, mission: Mission) -> None:
    order = contract(db, world, mission)
    receiver = buyer_city(db, world, order)
    state = load_state(db, world, receiver, catalog)
    position = db.get(CityPosition, (world.id, receiver.id))
    plan = decode(mission)
    if (state.time_us != mission.settled_us or mission.step != plan.turn_index or position is None
            or plan.points[mission.step] != (position.x, position.y)):
        raise RuntimeError('Trade delivery skipped its exact receiver boundary')
    assert state.plan is not None
    amount = carried(mission, order)
    room = max(0, state.plan.capacities[order.resource] - state.total(order.resource)) // Q
    accepted = min(amount, room)
    if not persistence.finalize_order(db, order, escrow.Delivery(order.quantity_milli, amount, accepted),
                                      uuid5(mission.id, 'market-arrival'), mission.settled_us):
        raise RuntimeError('Trade delivery step was already applied')
    trace = Trace()
    if accepted:
        change_stock(state, order.resource, accepted * Q, 'market_goods_delivered', trace)
    save_state(db, world, receiver, catalog, state, trace, order.id)
    mission.loot = {order.resource: amount - accepted} if amount > accepted else {}
    mission.outcome = ('market_delivered' if accepted == order.quantity_milli else
                       'market_delivery_lost' if amount == 0 else
                       'market_storage_full' if accepted == 0 else 'market_partial_delivery')
    replan_city(db, world, receiver, catalog)
    announce(db, world, seller, receiver, order)


def undelivered(db: Session, world: World, seller: City, mission: Mission) -> None:
    """Recall becomes irreversible or carrier dies: refund the unfulfilled order.

    Returning goods remain on the mission. Later return losses cannot change a
    payment for goods already delivered, or issue the same refund again.
    """
    if mission.kind != 'market_delivery':
        return
    order = contract(db, world, mission)
    if order.phase == 'settled':
        return
    receiver = buyer_city(db, world, order)
    amount = carried(mission, order)
    if persistence.finalize_order(db, order, escrow.Delivery(order.quantity_milli, amount, 0),
                                  uuid5(mission.id, 'market-undelivered'), mission.settled_us):
        announce(db, world, seller, receiver, order)
