"""Immutable per-city joining boundaries for versioned player protection."""
from alembic import op
import sqlalchemy as sa

revision = '0029'
down_revision = '0028'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('protection_anchors',
        sa.Column('world_id', sa.Uuid(), nullable=False), sa.Column('city_id', sa.Uuid(), nullable=False),
        sa.Column('account_id', sa.Uuid(), nullable=False), sa.Column('catalog_id', sa.String(64), nullable=False),
        sa.Column('started_us', sa.BigInteger(), nullable=False), sa.Column('beginner_until_us', sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint('world_id', 'city_id'),
        sa.ForeignKeyConstraint(['world_id', 'city_id', 'account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        sa.CheckConstraint('started_us>=0 AND beginner_until_us>started_us', name='protection_anchor_time'))
    op.execute("""CREATE FUNCTION protect_join_protection() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Protection joining anchor is immutable'; END $$""")
    op.execute("""CREATE TRIGGER protection_anchor_immutable BEFORE UPDATE OR DELETE ON protection_anchors
        FOR EACH ROW EXECUTE FUNCTION protect_join_protection()""")


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
