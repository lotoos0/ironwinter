"""World-scoped goods reservations, immutable trade terms and payment claims."""
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, Boolean, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class MarketOffer(Base):
    __tablename__ = 'market_offers'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'seller_city_id', 'seller_account_id'],
                             ['cities.world_id', 'cities.id', 'cities.account_id']),
        UniqueConstraint('world_id', 'id', 'seller_city_id', 'seller_account_id', 'resource',
                         'unit_price_milli', name='uq_market_offer_terms'),
        CheckConstraint("resource IN ('coal','oil','ore','steel','fuel','food','components')",
                        name='market_offer_resource'),
        CheckConstraint('quantity_milli BETWEEN 1 AND 1000000000 AND unit_price_milli BETWEEN 1 AND 1000000000',
                        name='market_offer_bounds'),
        CheckConstraint('available_milli >= 0 AND allocated_milli >= 0 AND withdrawn_milli >= 0 '
                        'AND available_milli + allocated_milli + withdrawn_milli = quantity_milli',
                        name='market_offer_conservation'),
        CheckConstraint('created_us >= 0 AND (NOT is_open OR withdrawn_milli = 0)', name='market_offer_state'),
        Index('ix_market_offer_listing', 'world_id', 'is_open', 'resource', 'created_us', 'id'),
        Index('ix_market_offer_seller', 'world_id', 'seller_account_id', 'created_us', 'id'),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    world_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    seller_city_id: Mapped[UUID]
    seller_account_id: Mapped[UUID]
    resource: Mapped[str] = mapped_column(String(16))
    quantity_milli: Mapped[int] = mapped_column(BigInteger)
    available_milli: Mapped[int] = mapped_column(BigInteger)
    allocated_milli: Mapped[int] = mapped_column(BigInteger, default=0)
    withdrawn_milli: Mapped[int] = mapped_column(BigInteger, default=0)
    unit_price_milli: Mapped[int] = mapped_column(BigInteger)
    created_us: Mapped[int] = mapped_column(BigInteger)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)


class MarketOrder(Base):
    __tablename__ = 'market_orders'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'offer_id', 'seller_city_id', 'seller_account_id', 'resource',
                              'unit_price_milli'],
                             ['market_offers.world_id', 'market_offers.id', 'market_offers.seller_city_id',
                              'market_offers.seller_account_id', 'market_offers.resource',
                              'market_offers.unit_price_milli']),
        ForeignKeyConstraint(['world_id', 'buyer_city_id', 'buyer_account_id'],
                             ['cities.world_id', 'cities.id', 'cities.account_id']),
        ForeignKeyConstraint(['world_id', 'mission_id', 'seller_city_id', 'seller_account_id', 'mission_kind'],
                             ['missions.world_id', 'missions.id', 'missions.city_id',
                              'missions.account_id', 'missions.kind']),
        UniqueConstraint('world_id', 'id'),
        UniqueConstraint('world_id', 'mission_id', name='uq_market_order_mission'),
        UniqueConstraint('world_id', 'settlement_event', name='uq_market_settlement_event'),
        CheckConstraint('seller_account_id <> buyer_account_id AND seller_city_id <> buyer_city_id',
                        name='market_order_counterparties'),
        CheckConstraint("mission_kind = 'market_delivery'", name='market_order_mission_kind'),
        CheckConstraint('quantity_milli BETWEEN 1 AND 1000000000 AND payment_milli BETWEEN 1 AND 1000000000000000 '
                        'AND payment_milli = (quantity_milli * unit_price_milli + 999) / 1000',
                        name='market_order_price'),
        CheckConstraint('arrival_carried_milli BETWEEN 0 AND quantity_milli '
                        'AND delivered_milli BETWEEN 0 AND arrival_carried_milli', name='market_order_goods'),
        CheckConstraint('seller_credits_milli >= 0 AND buyer_refund_milli >= 0 '
                        'AND seller_claimed_milli BETWEEN 0 AND seller_credits_milli '
                        'AND buyer_claimed_milli BETWEEN 0 AND buyer_refund_milli', name='market_order_claims'),
        CheckConstraint("((phase IN ('awaiting_dispatch','transit') AND settlement_event IS NULL "
                        'AND settled_us IS NULL AND seller_credits_milli = 0 AND buyer_refund_milli = 0 '
                        'AND arrival_carried_milli = 0 AND delivered_milli = 0) OR '
                        "(phase IN ('settled','cancelled') AND settlement_event IS NOT NULL "
                        'AND settled_us IS NOT NULL AND settled_us >= created_us '
                        'AND seller_credits_milli + buyer_refund_milli = payment_milli '
                        'AND seller_credits_milli = floor(payment_milli::numeric * delivered_milli / quantity_milli)))',
                        name='market_order_settlement'),
        CheckConstraint("((phase IN ('awaiting_dispatch','cancelled') AND mission_id IS NULL "
                        'AND dispatched_us IS NULL) OR '
                        "(phase IN ('transit','settled') AND mission_id IS NOT NULL "
                        'AND dispatched_us IS NOT NULL AND dispatched_us >= created_us '
                        'AND (settled_us IS NULL OR settled_us >= dispatched_us))) '
                        'AND created_us >= 0', name='market_order_lifecycle'),
        CheckConstraint("phase <> 'cancelled' OR (delivered_milli = 0 AND arrival_carried_milli = quantity_milli)",
                        name='market_order_cancellation'),
        Index('ix_market_order_seller', 'world_id', 'seller_account_id', 'created_us', 'id'),
        Index('ix_market_order_buyer', 'world_id', 'buyer_account_id', 'created_us', 'id'),
        Index('ix_market_order_offer', 'world_id', 'offer_id', 'id'),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    world_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    offer_id: Mapped[UUID]
    seller_city_id: Mapped[UUID]
    seller_account_id: Mapped[UUID]
    buyer_city_id: Mapped[UUID]
    buyer_account_id: Mapped[UUID]
    resource: Mapped[str] = mapped_column(String(16))
    unit_price_milli: Mapped[int] = mapped_column(BigInteger)
    quantity_milli: Mapped[int] = mapped_column(BigInteger)
    payment_milli: Mapped[int] = mapped_column(BigInteger)
    created_us: Mapped[int] = mapped_column(BigInteger)
    phase: Mapped[str] = mapped_column(String(20), default='awaiting_dispatch')
    mission_id: Mapped[UUID | None]
    mission_kind: Mapped[str] = mapped_column(String(16), default='market_delivery')
    dispatched_us: Mapped[int | None] = mapped_column(BigInteger)
    settlement_event: Mapped[UUID | None]
    settled_us: Mapped[int | None] = mapped_column(BigInteger)
    arrival_carried_milli: Mapped[int] = mapped_column(BigInteger, default=0)
    delivered_milli: Mapped[int] = mapped_column(BigInteger, default=0)
    seller_credits_milli: Mapped[int] = mapped_column(BigInteger, default=0)
    buyer_refund_milli: Mapped[int] = mapped_column(BigInteger, default=0)
    seller_claimed_milli: Mapped[int] = mapped_column(BigInteger, default=0)
    buyer_claimed_milli: Mapped[int] = mapped_column(BigInteger, default=0)
