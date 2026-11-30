from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.market.rules import MarketRules
from app.worlds.schemas import ClockView, Command

Resource = Literal['coal', 'oil', 'ore', 'steel', 'fuel', 'food', 'components']


class NewOffer(Command):
    resource: Resource
    quantity_milli: int = Field(strict=True, ge=1, le=10**9)
    unit_price_milli: int = Field(strict=True, ge=1, le=10**9)


class BuyOffer(Command):
    offer_id: UUID
    quantity_milli: int = Field(strict=True, ge=1, le=10**9)


class OfferAction(Command):
    offer_id: UUID


class OrderAction(Command):
    order_id: UUID


class OfferView(BaseModel):
    id: UUID
    seller_city_id: UUID
    seller_city_name: str
    seller_faction: str
    x: int
    y: int
    resource: str
    available_milli: int
    unit_price_milli: int


class OwnedOfferView(OfferView):
    is_open: bool
    quantity_milli: int
    allocated_milli: int
    withdrawn_milli: int
    withdrawable_milli: int = 0


class OrderView(BaseModel):
    id: UUID
    offer_id: UUID
    is_seller: bool
    seller_city_name: str
    buyer_city_name: str
    resource: str
    quantity_milli: int
    payment_milli: int
    phase: str
    created_us: int
    settled_us: int | None
    delivered_milli: int
    seller_credits_milli: int
    buyer_refund_milli: int
    seller_claimed_milli: int
    buyer_claimed_milli: int
    claimable_milli: int
    mission_id: UUID | None
    mission_status: str | None
    mission_outcome: str | None
    estimated_arrival_us: int | None
    rail_blocked: bool = False


class MarketView(BaseModel):
    city_id: UUID
    clock: ClockView
    simulated_us: int
    catching_up: bool
    quantity_scale: int
    rules: MarketRules
    facility_level: int
    operating: bool
    offer_limit: int
    offers_used: int
    order_limit: int
    orders_used: int
    goods_capacity_milli: int
    reserved_goods_milli: int
    balances: dict[str, int]
    claim_room_milli: int
    offers: list[OfferView]
    own_offers: list[OwnedOfferView]
    orders: list[OrderView]
