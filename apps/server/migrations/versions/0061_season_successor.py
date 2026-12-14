"""Associate a closed season with one clean successor season."""
import sqlalchemy as sa
from alembic import op

revision = '0061'
down_revision = '0060'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('world_seasons', sa.Column('successor_id', sa.Uuid(), nullable=True))
    op.create_foreign_key('fk_world_season_successor', 'world_seasons', 'world_seasons',
                          ['successor_id'], ['world_id'])
    op.create_unique_constraint('uq_world_season_successor', 'world_seasons', ['successor_id'])


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve season links')
