"""Append-only scoped diplomatic states and accepted war consequences."""
from alembic import op
import sqlalchemy as sa

revision = '0030'
down_revision = '0029'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('relation_events',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('world_id', sa.Uuid(), nullable=False),
        sa.Column('catalog_id', sa.String(64), nullable=False),
        sa.Column('first_city_id', sa.Uuid(), nullable=False),
        sa.Column('second_city_id', sa.Uuid(), nullable=False),
        sa.Column('actor_city_id', sa.Uuid(), nullable=False),
        sa.Column('actor_account_id', sa.Uuid(), nullable=False),
        sa.Column('relation', sa.String(24), nullable=False),
        sa.Column('action', sa.String(24), nullable=False),
        sa.Column('pair_revision', sa.BigInteger(), nullable=False),
        sa.Column('world_revision', sa.BigInteger(), nullable=False),
        sa.Column('issued_us', sa.BigInteger(), nullable=False),
        sa.Column('proposal_id', sa.Uuid(), nullable=True),
        sa.Column('proposer_city_id', sa.Uuid(), nullable=True),
        sa.Column('proposed_relation', sa.String(24), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['world_id','catalog_id'], ['worlds.id','worlds.catalog_id']),
        sa.ForeignKeyConstraint(['world_id','first_city_id'], ['cities.world_id','cities.id']),
        sa.ForeignKeyConstraint(['world_id','second_city_id'], ['cities.world_id','cities.id']),
        sa.ForeignKeyConstraint(['world_id','actor_city_id','actor_account_id'], ['cities.world_id','cities.id','cities.account_id']),
        sa.UniqueConstraint('world_id','first_city_id','second_city_id','pair_revision', name='uq_relation_pair_revision'),
        sa.UniqueConstraint('world_id','world_revision', name='uq_relation_world_revision'),
        sa.CheckConstraint('first_city_id<second_city_id AND actor_city_id IN (first_city_id,second_city_id) AND pair_revision>0 AND world_revision>0 AND issued_us>=0', name='relation_identity'),
        sa.CheckConstraint("relation IN ('neutral','hostile','war','non_aggression','trade_agreement','allied') AND action IN ('propose','accept','reject','withdraw','terminate','declare_war')", name='relation_state'),
        sa.CheckConstraint("((action='propose' AND proposal_id IS NOT NULL AND proposer_city_id=actor_city_id) OR (action<>'propose' AND proposal_id IS NULL)) AND (action<>'declare_war' OR relation='war')", name='relation_action'),
        sa.CheckConstraint("(proposal_id IS NULL AND proposer_city_id IS NULL AND proposed_relation IS NULL) OR (proposal_id IS NOT NULL AND proposer_city_id IS NOT NULL AND proposed_relation IS NOT NULL AND proposer_city_id IN (first_city_id,second_city_id) AND proposed_relation IN ('neutral','non_aggression','trade_agreement','allied'))", name='relation_proposal'))
    op.create_index('ix_relation_pair', 'relation_events', ['world_id','first_city_id','second_city_id','pair_revision'])
    op.create_index('ix_relation_first', 'relation_events', ['world_id','first_city_id','world_revision'])
    op.create_index('ix_relation_second', 'relation_events', ['world_id','second_city_id','world_revision'])
    op.create_index('ix_relation_actor', 'relation_events', ['world_id','actor_city_id','action','issued_us'])
    op.execute("""CREATE FUNCTION protect_relation_history() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Diplomatic history is immutable'; END $$""")
    op.execute("""CREATE TRIGGER relation_history_immutable BEFORE UPDATE OR DELETE ON relation_events
        FOR EACH ROW EXECUTE FUNCTION protect_relation_history()""")


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
