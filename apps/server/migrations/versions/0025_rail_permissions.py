"""Append-only explicit cross-city rail network and endpoint consent."""
from alembic import op
import sqlalchemy as sa

revision = '0025'
down_revision = '0024'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('rail_permits',
        sa.Column('id', sa.Uuid(), nullable=False), sa.Column('world_id', sa.Uuid(), nullable=False),
        sa.Column('catalog_id', sa.String(64), nullable=False),
        sa.Column('owner_city_id', sa.Uuid(), nullable=False), sa.Column('owner_account_id', sa.Uuid(), nullable=False),
        sa.Column('beneficiary_city_id', sa.Uuid(), nullable=False), sa.Column('beneficiary_account_id', sa.Uuid(), nullable=False),
        sa.Column('scope', sa.String(16), nullable=False), sa.Column('allowed', sa.Boolean(), nullable=False),
        sa.Column('issued_us', sa.BigInteger(), nullable=False), sa.Column('revision', sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['world_id', 'owner_city_id', 'owner_account_id'],
                                ['cities.world_id', 'cities.id', 'cities.account_id']),
        sa.ForeignKeyConstraint(['world_id', 'beneficiary_city_id', 'beneficiary_account_id'],
                                ['cities.world_id', 'cities.id', 'cities.account_id']),
        sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        sa.UniqueConstraint('world_id', 'revision', name='uq_rail_permit_revision'),
        sa.CheckConstraint("scope IN ('network','endpoint') AND owner_city_id<>beneficiary_city_id "
            'AND owner_account_id<>beneficiary_account_id AND issued_us>=0 AND revision>=0', name='rail_permit_scope'),
    )
    op.create_index('ix_rail_permit_current', 'rail_permits', ['world_id', 'owner_city_id', 'beneficiary_city_id', 'scope', 'revision'])
    op.create_index('ix_rail_permit_recipient', 'rail_permits', ['world_id', 'beneficiary_city_id', 'revision'])
    op.execute("""CREATE FUNCTION protect_rail_permit_history() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Rail permission history is immutable'; END $$""")
    op.execute("""CREATE TRIGGER rail_permit_history_immutable BEFORE UPDATE OR DELETE ON rail_permits
        FOR EACH ROW EXECUTE FUNCTION protect_rail_permit_history()""")


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
