"""Enable the Final Winter defense objective."""
from alembic import op

revision = '0064'
down_revision = '0063'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint('quest_type', 'quest_claims', type_='check')
    op.create_check_constraint('quest_type', 'quest_claims',
                               "quest IN ('build','recruit','research','expedition','hold_deposit','repel_raid')")


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve earned objectives')
