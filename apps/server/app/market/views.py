"""Read-only market book and private, counterparty-filtered contract views."""
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import own_city, world_clock
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import project_timeline
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.market.models import MarketOffer, MarketOrder
from app.market.schemas import MarketView, OfferView, OrderView, OwnedOfferView, Resource
from app.market.service import active, book_usage, facility, orders_used
from app.simulation.clock import game_time
from app.worlds.models import Membership, World
from app.worlds.service import clock_view, member, world_catalog


def offers(db: Session, world: World, owner: UUID, *, own: bool, resource: Resource | None,
           offset: int, limit: int) -> list[OfferView] | list[OwnedOfferView]:
    query = select(MarketOffer, City.name, Membership.faction, CityPosition.x, CityPosition.y).join(
        City, City.id == MarketOffer.seller_city_id).join(Membership,
        (Membership.world_id == MarketOffer.world_id) & (Membership.account_id == MarketOffer.seller_account_id)
        ).join(CityPosition, (CityPosition.world_id == MarketOffer.world_id) & (CityPosition.city_id == City.id)
        ).where(MarketOffer.world_id == world.id, MarketOffer.catalog_id == world.catalog_id)
    if own:
        query = query.where(MarketOffer.seller_account_id == owner)
    else:
        query = query.where(MarketOffer.is_open.is_(True), MarketOffer.available_milli > 0)
    if resource is not None:
        query = query.where(MarketOffer.resource == resource)
    rows = db.execute(query.order_by(MarketOffer.created_us.desc(), MarketOffer.id.desc()).offset(offset).limit(limit))
    if own:
        return [OwnedOfferView(id=row.id, seller_city_id=row.seller_city_id, seller_city_name=name,
            seller_faction=faction, x=x, y=y, resource=row.resource, available_milli=row.available_milli,
            unit_price_milli=row.unit_price_milli, is_open=row.is_open, quantity_milli=row.quantity_milli,
            allocated_milli=row.allocated_milli, withdrawn_milli=row.withdrawn_milli)
            for row, name, faction, x, y in rows]
    return [OfferView(id=row.id, seller_city_id=row.seller_city_id, seller_city_name=name,
        seller_faction=faction, x=x, y=y, resource=row.resource, available_milli=row.available_milli,
        unit_price_milli=row.unit_price_milli) for row, name, faction, x, y in rows]


def orders(db: Session, world: World, owner: UUID, offset: int, limit: int) -> list[OrderView]:
    rows = list(db.scalars(select(MarketOrder).where(MarketOrder.world_id == world.id,
        MarketOrder.catalog_id == world.catalog_id,
        or_(MarketOrder.seller_account_id == owner, MarketOrder.buyer_account_id == owner)
        ).order_by(MarketOrder.created_us.desc(), MarketOrder.id.desc()).offset(offset).limit(limit)))
    city_ids = {identifier for row in rows for identifier in [row.seller_city_id, row.buyer_city_id]}
    city_names = {identifier: name for identifier, name in db.execute(select(City.id, City.name)
        .where(City.world_id == world.id, City.id.in_(city_ids)))}
    mission_ids = {row.mission_id for row in rows if row.mission_id is not None}
    missions = {m.id: m for m in db.scalars(select(Mission).where(Mission.world_id == world.id,
        Mission.id.in_(mission_ids)))}
    result = []
    for row in rows:
        mission = missions.get(row.mission_id) if row.mission_id else None
        from app.logistics.disruption import waiting_since
        rail_blocked = bool(mission and mission.status != 'completed' and waiting_since(mission) is not None)
        eta = None
        if mission and mission.status == 'outbound' and mission.recall_requested_us is None and not rail_blocked:
            plan = decode(mission)
            stock = stock_state(mission, plan)
            eta = mission.due_us + sum(plan.durations_us[mission.step + 1:plan.turn_index]) * (2 if stock.slow else 1)
        is_seller = row.seller_account_id == owner
        result.append(OrderView(id=row.id, offer_id=row.offer_id, is_seller=is_seller,
            seller_city_name=city_names[row.seller_city_id], buyer_city_name=city_names[row.buyer_city_id],
            resource=row.resource, quantity_milli=row.quantity_milli, payment_milli=row.payment_milli,
            phase=row.phase, created_us=row.created_us, settled_us=row.settled_us, delivered_milli=row.delivered_milli,
            seller_credits_milli=row.seller_credits_milli, buyer_refund_milli=row.buyer_refund_milli,
            seller_claimed_milli=row.seller_claimed_milli, buyer_claimed_milli=row.buyer_claimed_milli,
            claimable_milli=row.seller_credits_milli - row.seller_claimed_milli if is_seller else
                            row.buyer_refund_milli - row.buyer_claimed_milli,
            mission_id=row.mission_id if is_seller else None,
            mission_status=mission.status if mission else None, mission_outcome=mission.outcome if mission else None,
            estimated_arrival_us=eta, rail_blocked=rail_blocked and (is_seller or row.phase == 'transit')))
    return result


def overview(db: Session, world: World, owner: UUID, resource: Resource | None,
             book_offset: int, offer_offset: int, order_offset: int, limit: int) -> MarketView:
    member(db, world.id, owner)
    city, catalog = own_city(db, world.id, owner), world_catalog(db, world)
    rules = active(catalog)
    now, clock = datetime.now(UTC), world_clock(db, world)
    target = game_time(clock, now)
    state, _, trace = project_timeline(db, world, city, catalog, target)
    level, operating = facility(state, rules)
    count, goods = book_usage(db, world, city)
    # The branches return precise DTO types; no private fields enter the public book.
    public = offers(db, world, owner, own=False, resource=resource, offset=book_offset, limit=limit)
    own = offers(db, world, owner, own=True, resource=resource, offset=offer_offset, limit=limit)
    assert state.plan is not None
    owned_views = [OwnedOfferView.model_validate(v.model_dump()) for v in own]
    for item in owned_views:
        item.withdrawable_milli = (min(item.available_milli,
            max(0, state.plan.capacities[item.resource] - state.total(item.resource)) // Q)
            if not item.is_open else 0)
    return MarketView(city_id=city.id, clock=clock_view(clock, now), simulated_us=state.time_us,
        catching_up=state.time_us < target or trace.pending_events, quantity_scale=catalog.quantity_scale,
        rules=rules, facility_level=level, operating=operating, offers_used=count,
        offer_limit=min(rules.maximum_offers, level * rules.offers_per_level),
        order_limit=rules.maximum_orders, orders_used=orders_used(db, world, city),
        goods_capacity_milli=rules.goods_per_level * level * catalog.quantity_scale,
        reserved_goods_milli=goods, balances={r: a // Q for r, a in state.stocks.items()},
        claim_room_milli=max(0, state.plan.capacities['credits'] - state.total('credits')) // Q,
        offers=[OfferView.model_validate(v.model_dump()) for v in public],
        own_offers=owned_views,
        orders=orders(db, world, owner, order_offset, limit))
