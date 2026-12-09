"""Bounded private incoming encounter history lookup."""
from alembic import op

revision = '0039'
down_revision = '0038'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index('ix_interception_battle_target', 'interception_battles', ['world_id', 'target_city_id', 'settled_us'])


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
