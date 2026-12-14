"""Persist the simulation schedule of opt-in season worlds."""
import sqlalchemy as sa
from alembic import op

revision = '0058'
down_revision = '0057'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'world_seasons',
        sa.Column('world_id', sa.Uuid(), sa.ForeignKey('worlds.id'), primary_key=True),
        sa.Column('start_us', sa.BigInteger(), nullable=False),
        sa.Column('days', sa.Integer(), nullable=False),
        sa.CheckConstraint('start_us >= 0 AND days BETWEEN 90 AND 180', name='season_bounds'),
    )


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve configured seasons')
