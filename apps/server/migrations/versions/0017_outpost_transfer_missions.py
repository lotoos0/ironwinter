"""Owned remote supply, collection and delivered upgrade missions."""
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("mission_state", "missions", type_="check")
    op.create_check_constraint("mission_state", "missions",
        "kind IN ('scout','expedition','boss_claim','outpost_found','outpost_supply','outpost_collect','outpost_upgrade') AND status IN ('outbound','returning','completed')")


def downgrade() -> None:
    raise RuntimeError("Remote transfer history requires forward fixes")
