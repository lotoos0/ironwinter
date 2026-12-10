"""Append-only recipient reinforcement consent, source gated."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0040'
down_revision = '0039'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('reinforcement_permits',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('world_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('catalog_id', sa.String(64), nullable=False),
        sa.Column('recipient_city_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('recipient_account_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('provider_city_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('provider_account_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('allowed', sa.Boolean(), nullable=False),
        sa.Column('issued_us', sa.BigInteger(), nullable=False),
        sa.Column('revision', sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        sa.ForeignKeyConstraint(['world_id', 'recipient_city_id', 'recipient_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        sa.ForeignKeyConstraint(['world_id', 'provider_city_id', 'provider_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        sa.UniqueConstraint('world_id', 'revision', name='uq_reinforcement_permit_revision'),
        sa.UniqueConstraint('world_id', 'id', 'recipient_city_id', 'provider_city_id', name='uq_reinforcement_permit_scope'),
        sa.CheckConstraint('recipient_city_id<>provider_city_id AND recipient_account_id<>provider_account_id '
            'AND issued_us>=0 AND revision>=0', name='reinforcement_permit_bounds'))
    op.create_index('ix_reinforcement_permit_pair', 'reinforcement_permits',
        ['world_id', 'recipient_city_id', 'provider_city_id', 'revision'])
    op.execute("""CREATE FUNCTION immutable_reinforcement_permit() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Reinforcement consent history is immutable'; END $$""")
    op.execute('CREATE TRIGGER immutable_reinforcement_permit BEFORE UPDATE OR DELETE ON reinforcement_permits '
        'FOR EACH ROW EXECUTE FUNCTION immutable_reinforcement_permit()')


def downgrade():
    op.drop_table('reinforcement_permits')
    op.execute('DROP FUNCTION immutable_reinforcement_permit()')
