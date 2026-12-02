"""Append-only scoped recipient mission consent; no existing world activation."""
from alembic import op
import sqlalchemy as sa

revision = '0027'
down_revision = '0026'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('supply_permits',
        sa.Column('id', sa.Uuid(), nullable=False), sa.Column('world_id', sa.Uuid(), nullable=False),
        sa.Column('catalog_id', sa.String(64), nullable=False),
        sa.Column('recipient_id', sa.Uuid(), nullable=False), sa.Column('recipient_kind', sa.String(16), nullable=False),
        sa.Column('owner_city_id', sa.Uuid(), nullable=False), sa.Column('owner_account_id', sa.Uuid(), nullable=False),
        sa.Column('beneficiary_city_id', sa.Uuid(), nullable=False), sa.Column('beneficiary_account_id', sa.Uuid(), nullable=False),
        sa.Column('allowed', sa.Boolean(), nullable=False), sa.Column('issued_us', sa.BigInteger(), nullable=False),
        sa.Column('revision', sa.BigInteger(), nullable=False), sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        sa.ForeignKeyConstraint(['world_id', 'recipient_id', 'owner_city_id', 'owner_account_id', 'recipient_kind'],
            ['missions.world_id', 'missions.id', 'missions.city_id', 'missions.account_id', 'missions.kind']),
        sa.ForeignKeyConstraint(['world_id', 'beneficiary_city_id', 'beneficiary_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        sa.UniqueConstraint('world_id', 'revision', name='uq_supply_permit_revision'),
        sa.CheckConstraint("recipient_kind<>'field_supply' AND owner_city_id<>beneficiary_city_id "
            'AND owner_account_id<>beneficiary_account_id AND issued_us>=0 AND revision>=0', name='supply_permit_scope'))
    op.create_index('ix_supply_permit_current', 'supply_permits', ['world_id', 'recipient_id', 'beneficiary_city_id', 'revision'])
    op.create_index('ix_supply_permit_owner', 'supply_permits', ['world_id', 'owner_city_id', 'revision'])
    op.create_index('ix_supply_permit_beneficiary', 'supply_permits', ['world_id', 'beneficiary_city_id', 'revision'])
    op.execute("""CREATE FUNCTION protect_supply_permit_history() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Supply permission history is immutable'; END $$""")
    op.execute("""CREATE TRIGGER supply_permit_history_immutable BEFORE UPDATE OR DELETE ON supply_permits
        FOR EACH ROW EXECUTE FUNCTION protect_supply_permit_history()""")


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
