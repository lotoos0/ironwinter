"""Immutable owned-battle recovery evidence and authoritative event order."""
from alembic import op
import sqlalchemy as sa

revision = '0031'
down_revision = '0030'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint('uq_battle_owner', 'battles', ['world_id', 'id', 'city_id', 'account_id'])
    op.create_table('battle_recoveries',
        sa.Column('world_id', sa.Uuid(), nullable=False), sa.Column('battle_id', sa.Uuid(), nullable=False),
        sa.Column('city_id', sa.Uuid(), nullable=False), sa.Column('account_id', sa.Uuid(), nullable=False),
        sa.Column('catalog_id', sa.String(64), nullable=False), sa.Column('world_revision', sa.BigInteger(), nullable=False),
        sa.Column('issued_us', sa.BigInteger(), nullable=False), sa.Column('until_us', sa.BigInteger(), nullable=False),
        sa.Column('initial_hp_milli', sa.BigInteger(), nullable=False), sa.Column('lost_hp_milli', sa.BigInteger(), nullable=False),
        sa.Column('lost_manpower', sa.BigInteger(), nullable=False), sa.PrimaryKeyConstraint('world_id', 'battle_id'),
        sa.ForeignKeyConstraint(['world_id', 'battle_id', 'city_id', 'account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        sa.ForeignKeyConstraint(['world_id', 'city_id'], ['protection_anchors.world_id', 'protection_anchors.city_id']),
        sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        sa.UniqueConstraint('world_id', 'world_revision', name='uq_recovery_world_revision'),
        sa.CheckConstraint('issued_us>=0 AND until_us>issued_us AND world_revision>0', name='recovery_time'),
        sa.CheckConstraint('initial_hp_milli>0 AND lost_hp_milli>0 AND lost_hp_milli<=initial_hp_milli AND lost_manpower>0',
            name='recovery_loss'))
    op.create_index('ix_recovery_city_revision', 'battle_recoveries', ['world_id', 'city_id', 'world_revision'])
    op.execute("""CREATE FUNCTION protect_battle_recovery() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Battle recovery evidence is immutable'; END $$""")
    op.execute("""CREATE TRIGGER battle_recovery_immutable BEFORE UPDATE OR DELETE ON battle_recoveries
        FOR EACH ROW EXECUTE FUNCTION protect_battle_recovery()""")


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
