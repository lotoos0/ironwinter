"""World-scoped commanders, physical equipment and idempotent action rewards."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('equipment_stocks',
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('city_id', sa.Uuid(), nullable=False),
    sa.Column('item', sa.String(length=40), nullable=False),
    sa.Column('account_id', sa.Uuid(), nullable=False),
    sa.Column('count', sa.Integer(), nullable=False),
    sa.CheckConstraint('count BETWEEN 0 AND 10000', name='equipment_stock_count'),
    sa.ForeignKeyConstraint(['world_id', 'city_id', 'account_id'], ['cities.world_id', 'cities.id', 'cities.account_id'], ),
    sa.PrimaryKeyConstraint('world_id', 'city_id', 'item')
    )
    op.create_table('commanders',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('city_id', sa.Uuid(), nullable=False),
    sa.Column('account_id', sa.Uuid(), nullable=False),
    sa.Column('catalog_id', sa.String(length=64), nullable=False),
    sa.Column('call_sign', sa.String(length=40), nullable=False),
    sa.Column('rarity', sa.String(length=16), nullable=False),
    sa.Column('base_attributes', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('experience', sa.Integer(), nullable=False),
    sa.Column('skills', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('equipment', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('role', sa.String(length=16), nullable=True),
    sa.Column('army_id', sa.Uuid(), nullable=True),
    sa.Column('condition', sa.String(length=16), nullable=False),
    sa.Column('unavailable_until_us', sa.BigInteger(), nullable=False),
    sa.Column('recruited_us', sa.BigInteger(), nullable=False),
    sa.CheckConstraint("(role IS NULL AND army_id IS NULL) OR (role IS NOT NULL AND role = 'army' AND army_id IS NOT NULL) OR (role IS NOT NULL AND role IN ('industry','research') AND army_id IS NULL)", name='commander_assignment'),
    sa.CheckConstraint("condition IN ('ready','wounded','captured') AND unavailable_until_us >= 0 AND ((condition = 'ready' AND unavailable_until_us = 0) OR (condition <> 'ready' AND unavailable_until_us > 0 AND role IS NULL))", name='commander_recovery'),
    sa.CheckConstraint("jsonb_typeof(base_attributes) = 'object' AND base_attributes ?& ARRAY['warfare','engineering','logistics','leadership','survival','intelligence'] AND base_attributes - ARRAY['warfare','engineering','logistics','leadership','survival','intelligence'] = '{}'::jsonb AND (jsonb_typeof(base_attributes->'warfare') = 'number' AND (base_attributes->>'warfare')::numeric BETWEEN 1 AND 100 AND mod((base_attributes->>'warfare')::numeric, 1) = 0) AND (jsonb_typeof(base_attributes->'engineering') = 'number' AND (base_attributes->>'engineering')::numeric BETWEEN 1 AND 100 AND mod((base_attributes->>'engineering')::numeric, 1) = 0) AND (jsonb_typeof(base_attributes->'logistics') = 'number' AND (base_attributes->>'logistics')::numeric BETWEEN 1 AND 100 AND mod((base_attributes->>'logistics')::numeric, 1) = 0) AND (jsonb_typeof(base_attributes->'leadership') = 'number' AND (base_attributes->>'leadership')::numeric BETWEEN 1 AND 100 AND mod((base_attributes->>'leadership')::numeric, 1) = 0) AND (jsonb_typeof(base_attributes->'survival') = 'number' AND (base_attributes->>'survival')::numeric BETWEEN 1 AND 100 AND mod((base_attributes->>'survival')::numeric, 1) = 0) AND (jsonb_typeof(base_attributes->'intelligence') = 'number' AND (base_attributes->>'intelligence')::numeric BETWEEN 1 AND 100 AND mod((base_attributes->>'intelligence')::numeric, 1) = 0)", name='commander_attributes'),
    sa.CheckConstraint("jsonb_typeof(skills) = 'object' AND jsonb_typeof(equipment) = 'object'", name='commander_json_objects'),
    sa.CheckConstraint("rarity IN ('common','uncommon','rare','epic','legendary','mythic')", name='commander_rarity'),
    sa.CheckConstraint('experience BETWEEN 0 AND 240100 AND recruited_us >= 0', name='commander_progress'),
    sa.ForeignKeyConstraint(['world_id', 'army_id', 'city_id', 'account_id'], ['armies.world_id', 'armies.id', 'armies.city_id', 'armies.account_id'], ),
    sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id'], ),
    sa.ForeignKeyConstraint(['world_id', 'city_id', 'account_id'], ['cities.world_id', 'cities.id', 'cities.account_id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('world_id', 'id')
    )
    op.create_index('ix_commanders_army', 'commanders', ['world_id', 'army_id'], unique=True, postgresql_where=sa.text('army_id IS NOT NULL'))
    op.create_index('ix_commanders_civic', 'commanders', ['world_id', 'city_id', 'role'], unique=True, postgresql_where=sa.text("role IN ('industry','research')"))
    op.create_index('ix_commanders_owner', 'commanders', ['world_id', 'city_id', 'id'], unique=False)
    op.create_index('ix_commanders_recovery', 'commanders', ['world_id', 'unavailable_until_us', 'id'], unique=False, postgresql_where=sa.text("condition <> 'ready'"))
    op.create_table('equipment_ledger',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('city_id', sa.Uuid(), nullable=False),
    sa.Column('item', sa.String(length=40), nullable=False),
    sa.Column('delta', sa.Integer(), nullable=False),
    sa.Column('reason', sa.String(length=32), nullable=False),
    sa.Column('correlation_id', sa.Uuid(), nullable=False),
    sa.Column('game_us', sa.BigInteger(), nullable=False),
    sa.CheckConstraint('delta <> 0 AND game_us >= 0', name='equipment_ledger_bounds'),
    sa.ForeignKeyConstraint(['world_id', 'city_id', 'item'], ['equipment_stocks.world_id', 'equipment_stocks.city_id', 'equipment_stocks.item'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_equipment_ledger_city', 'equipment_ledger', ['world_id', 'city_id', 'game_us', 'id'], unique=False)
    op.create_table('commander_rewards',
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('commander_id', sa.Uuid(), nullable=False),
    sa.Column('event_id', sa.Uuid(), nullable=False),
    sa.Column('source', sa.String(length=80), nullable=False),
    sa.Column('game_us', sa.BigInteger(), nullable=False),
    sa.Column('experience', sa.Integer(), nullable=False),
    sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.CheckConstraint('experience BETWEEN 0 AND 1000 AND game_us >= 0', name='commander_reward_bounds'),
    sa.ForeignKeyConstraint(['world_id', 'commander_id'], ['commanders.world_id', 'commanders.id'], ),
    sa.PrimaryKeyConstraint('world_id', 'commander_id', 'event_id')
    )
    op.create_index('ix_commander_reward_source', 'commander_rewards', ['world_id', 'commander_id', 'source', 'game_us'], unique=False)


def downgrade() -> None:
    raise RuntimeError("Commander ownership and reward histories require forward migrations")

