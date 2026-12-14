"""Store one reward receipt for each completed quest and period."""
import sqlalchemy as sa
from alembic import op

revision = '0059'
down_revision = '0058'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'quest_claims',
        sa.Column('world_id', sa.Uuid(), primary_key=True),
        sa.Column('city_id', sa.Uuid(), primary_key=True),
        sa.Column('quest', sa.String(16), primary_key=True),
        sa.Column('period_start_us', sa.BigInteger(), primary_key=True),
        sa.Column('claimed_us', sa.BigInteger(), nullable=False),
        sa.Column('evidence_id', sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(['world_id', 'city_id'], ['cities.world_id', 'cities.id']),
        sa.ForeignKeyConstraint(['world_id'], ['world_seasons.world_id']),
        sa.CheckConstraint("quest IN ('build','recruit','research','expedition')"),
        sa.CheckConstraint('period_start_us >= 0 AND claimed_us >= period_start_us'),
    )


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve quest claims')
