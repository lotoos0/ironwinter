"""Enable the Resource Wars deposit objective."""
from alembic import op

revision = '0063'
down_revision = '0062'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint('quest_claims_quest_check', 'quest_claims', type_='check')
    op.create_check_constraint('quest_type', 'quest_claims',
                               "quest IN ('build','recruit','research','expedition','hold_deposit')")


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve earned objectives')
