"""market escrow"""
from alembic import op
import sqlalchemy as sa


revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The referenced owner/kind key must exist before the new order foreign key.
    op.create_unique_constraint('uq_mission_owner_kind', 'missions', ['world_id', 'id', 'city_id', 'account_id', 'kind'])
    op.drop_constraint('mission_state', 'missions', type_='check')
    op.create_check_constraint('mission_state', 'missions',
        "kind IN ('scout','expedition','boss_claim','outpost_found','outpost_supply',"
        "'outpost_collect','outpost_upgrade','market_delivery') "
        "AND status IN ('outbound','returning','completed')")
    op.create_table('market_offers',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('catalog_id', sa.String(length=64), nullable=False),
    sa.Column('seller_city_id', sa.Uuid(), nullable=False),
    sa.Column('seller_account_id', sa.Uuid(), nullable=False),
    sa.Column('resource', sa.String(length=16), nullable=False),
    sa.Column('quantity_milli', sa.BigInteger(), nullable=False),
    sa.Column('available_milli', sa.BigInteger(), nullable=False),
    sa.Column('allocated_milli', sa.BigInteger(), nullable=False),
    sa.Column('withdrawn_milli', sa.BigInteger(), nullable=False),
    sa.Column('unit_price_milli', sa.BigInteger(), nullable=False),
    sa.Column('created_us', sa.BigInteger(), nullable=False),
    sa.Column('is_open', sa.Boolean(), nullable=False),
    sa.CheckConstraint("resource IN ('coal','oil','ore','steel','fuel','food','components')", name='market_offer_resource'),
    sa.CheckConstraint('available_milli >= 0 AND allocated_milli >= 0 AND withdrawn_milli >= 0 AND available_milli + allocated_milli + withdrawn_milli = quantity_milli', name='market_offer_conservation'),
    sa.CheckConstraint('created_us >= 0 AND (NOT is_open OR withdrawn_milli = 0)', name='market_offer_state'),
    sa.CheckConstraint('quantity_milli BETWEEN 1 AND 1000000000 AND unit_price_milli BETWEEN 1 AND 1000000000', name='market_offer_bounds'),
    sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id'], ),
    sa.ForeignKeyConstraint(['world_id', 'seller_city_id', 'seller_account_id'], ['cities.world_id', 'cities.id', 'cities.account_id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('world_id', 'id', 'seller_city_id', 'seller_account_id', 'resource', 'unit_price_milli', name='uq_market_offer_terms')
    )
    op.create_index('ix_market_offer_listing', 'market_offers', ['world_id', 'is_open', 'resource', 'created_us', 'id'], unique=False)
    op.create_index('ix_market_offer_seller', 'market_offers', ['world_id', 'seller_account_id', 'created_us', 'id'], unique=False)
    op.create_table('market_orders',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('catalog_id', sa.String(length=64), nullable=False),
    sa.Column('offer_id', sa.Uuid(), nullable=False),
    sa.Column('seller_city_id', sa.Uuid(), nullable=False),
    sa.Column('seller_account_id', sa.Uuid(), nullable=False),
    sa.Column('buyer_city_id', sa.Uuid(), nullable=False),
    sa.Column('buyer_account_id', sa.Uuid(), nullable=False),
    sa.Column('resource', sa.String(length=16), nullable=False),
    sa.Column('unit_price_milli', sa.BigInteger(), nullable=False),
    sa.Column('quantity_milli', sa.BigInteger(), nullable=False),
    sa.Column('payment_milli', sa.BigInteger(), nullable=False),
    sa.Column('created_us', sa.BigInteger(), nullable=False),
    sa.Column('phase', sa.String(length=20), nullable=False),
    sa.Column('mission_id', sa.Uuid(), nullable=True),
    sa.Column('mission_kind', sa.String(length=16), nullable=False),
    sa.Column('dispatched_us', sa.BigInteger(), nullable=True),
    sa.Column('settlement_event', sa.Uuid(), nullable=True),
    sa.Column('settled_us', sa.BigInteger(), nullable=True),
    sa.Column('arrival_carried_milli', sa.BigInteger(), nullable=False),
    sa.Column('delivered_milli', sa.BigInteger(), nullable=False),
    sa.Column('seller_credits_milli', sa.BigInteger(), nullable=False),
    sa.Column('buyer_refund_milli', sa.BigInteger(), nullable=False),
    sa.Column('seller_claimed_milli', sa.BigInteger(), nullable=False),
    sa.Column('buyer_claimed_milli', sa.BigInteger(), nullable=False),
    sa.CheckConstraint("((phase IN ('awaiting_dispatch','cancelled') AND mission_id IS NULL AND dispatched_us IS NULL) OR (phase IN ('transit','settled') AND mission_id IS NOT NULL AND dispatched_us IS NOT NULL AND dispatched_us >= created_us AND (settled_us IS NULL OR settled_us >= dispatched_us))) AND created_us >= 0", name='market_order_lifecycle'),
    sa.CheckConstraint("((phase IN ('awaiting_dispatch','transit') AND settlement_event IS NULL AND settled_us IS NULL AND seller_credits_milli = 0 AND buyer_refund_milli = 0 AND arrival_carried_milli = 0 AND delivered_milli = 0) OR (phase IN ('settled','cancelled') AND settlement_event IS NOT NULL AND settled_us IS NOT NULL AND settled_us >= created_us AND seller_credits_milli + buyer_refund_milli = payment_milli AND seller_credits_milli = floor(payment_milli::numeric * delivered_milli / quantity_milli)))", name='market_order_settlement'),
    sa.CheckConstraint("mission_kind = 'market_delivery'", name='market_order_mission_kind'),
    sa.CheckConstraint("phase <> 'cancelled' OR (delivered_milli = 0 AND arrival_carried_milli = quantity_milli)", name='market_order_cancellation'),
    sa.CheckConstraint('arrival_carried_milli BETWEEN 0 AND quantity_milli AND delivered_milli BETWEEN 0 AND arrival_carried_milli', name='market_order_goods'),
    sa.CheckConstraint('quantity_milli BETWEEN 1 AND 1000000000 AND payment_milli BETWEEN 1 AND 1000000000000000 AND payment_milli = (quantity_milli * unit_price_milli + 999) / 1000', name='market_order_price'),
    sa.CheckConstraint('seller_account_id <> buyer_account_id AND seller_city_id <> buyer_city_id', name='market_order_counterparties'),
    sa.CheckConstraint('seller_credits_milli >= 0 AND buyer_refund_milli >= 0 AND seller_claimed_milli BETWEEN 0 AND seller_credits_milli AND buyer_claimed_milli BETWEEN 0 AND buyer_refund_milli', name='market_order_claims'),
    sa.ForeignKeyConstraint(['world_id', 'buyer_city_id', 'buyer_account_id'], ['cities.world_id', 'cities.id', 'cities.account_id'], ),
    sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id'], ),
    sa.ForeignKeyConstraint(['world_id', 'mission_id', 'seller_city_id', 'seller_account_id', 'mission_kind'], ['missions.world_id', 'missions.id', 'missions.city_id', 'missions.account_id', 'missions.kind'], ),
    sa.ForeignKeyConstraint(['world_id', 'offer_id', 'seller_city_id', 'seller_account_id', 'resource', 'unit_price_milli'], ['market_offers.world_id', 'market_offers.id', 'market_offers.seller_city_id', 'market_offers.seller_account_id', 'market_offers.resource', 'market_offers.unit_price_milli'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('world_id', 'id'),
    sa.UniqueConstraint('world_id', 'mission_id', name='uq_market_order_mission'),
    sa.UniqueConstraint('world_id', 'settlement_event', name='uq_market_settlement_event')
    )
    op.create_index('ix_market_order_buyer', 'market_orders', ['world_id', 'buyer_account_id', 'created_us', 'id'], unique=False)
    op.create_index('ix_market_order_offer', 'market_orders', ['world_id', 'offer_id', 'id'], unique=False)
    op.create_index('ix_market_order_seller', 'market_orders', ['world_id', 'seller_account_id', 'created_us', 'id'], unique=False)


def downgrade() -> None:
    raise RuntimeError("Trade ownership and financial histories require a forward migration")
