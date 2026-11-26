"""Approved multiplayer-first scope and audited administrator tools."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "76bceec7a67b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.drop_constraint("world_mode", "worlds", type_="check")
    # Preserve already-created draft test worlds and their gameplay state.
    op.execute("UPDATE worlds SET mode='development', owner_id=NULL WHERE mode='private'")
    op.create_check_constraint("world_mode", "worlds", "mode IN ('public','development')")
    op.create_table("admin_audit",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("world_id", sa.Uuid(), sa.ForeignKey("worlds.id"), nullable=True),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_admin_audit_actor_id", "admin_audit", ["actor_id"])
    op.create_index("ix_admin_audit_world_id", "admin_audit", ["world_id"])
    op.create_index("ix_admin_audit_created_at", "admin_audit", ["created_at"])


def downgrade() -> None:
    raise RuntimeError("Scope rollback requires an operator-approved migration preserving admin audit")
