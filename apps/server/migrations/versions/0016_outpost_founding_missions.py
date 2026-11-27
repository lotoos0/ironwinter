"""Physical founding missions, reserved personnel and distinct returning cargo."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("missions", sa.Column("outpost_id", sa.Uuid(), nullable=True))
    for name in ("personnel", "lost_personnel"):
        op.add_column("missions", sa.Column(name, sa.Integer(), nullable=False, server_default="0"))
    op.add_column("missions", sa.Column("operation", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")))
    op.add_column("missions", sa.Column("cargo_reason", sa.String(32), nullable=False, server_default="expedition_loot"))
    op.create_foreign_key(None, "missions", "outposts", ["world_id", "outpost_id"], ["world_id", "id"])
    op.create_check_constraint("mission_personnel", "missions", "personnel BETWEEN 0 AND 10 AND lost_personnel BETWEEN 0 AND 10")
    op.drop_constraint("mission_state", "missions", type_="check")
    op.create_check_constraint("mission_state", "missions", "kind IN ('scout','expedition','boss_claim','outpost_found') AND status IN ('outbound','returning','completed')")


def downgrade() -> None:
    raise RuntimeError("Founding cargo/personnel history requires forward fixes")
