"""Persist cosmetic placements from season archival."""
import sqlalchemy as sa
from alembic import op

revision = '0062'
down_revision = '0061'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'season_medals',
        sa.Column('world_id', sa.Uuid(), sa.ForeignKey('final_standings.world_id'), primary_key=True),
        sa.Column('city_id', sa.Uuid(), nullable=False),
        sa.Column('account_id', sa.Uuid(), primary_key=True),
        sa.Column('place', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['world_id', 'city_id', 'account_id'], ['cities.world_id', 'cities.id', 'cities.account_id']),
        sa.UniqueConstraint('world_id', 'place', name='uq_season_medal_place'),
        sa.CheckConstraint('place BETWEEN 1 AND 3'),
    )
    op.create_index('ix_season_medals_account_id', 'season_medals', ['account_id'])
    op.execute("""CREATE TRIGGER season_medals_immutable BEFORE UPDATE OR DELETE ON season_medals
        FOR EACH ROW EXECUTE FUNCTION reject_final_standings_change()""")


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve season medals')
