"""Durable scoped scout travel with immutable plans and exact carried inventory."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("missions",
        sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("world_id", sa.Uuid(), nullable=False),
        sa.Column("city_id", sa.Uuid(), nullable=False), sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("army_id", sa.Uuid(), nullable=False),
        sa.Column("catalog_id", sa.String(64), sa.ForeignKey("catalog_versions.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False), sa.Column("status", sa.String(16), nullable=False),
        sa.Column("started_us", sa.BigInteger(), nullable=False), sa.Column("settled_us", sa.BigInteger(), nullable=False),
        sa.Column("due_us", sa.BigInteger(), nullable=False), sa.Column("step", sa.Integer(), nullable=False),
        sa.Column("plan", postgresql.JSONB(), nullable=False), sa.Column("plan_hash", sa.String(64), nullable=False),
        sa.Column("supplies", postgresql.JSONB(), nullable=False), sa.Column("returned", postgresql.JSONB(), nullable=False),
        sa.ForeignKeyConstraint(["world_id", "army_id", "city_id", "account_id"],
            ["armies.world_id", "armies.id", "armies.city_id", "armies.account_id"]),
        sa.CheckConstraint("kind = 'scout' AND status IN ('outbound','returning','completed')", name="mission_state"),
        sa.CheckConstraint("started_us >= 0 AND settled_us >= started_us AND due_us >= settled_us AND step >= 0", name="mission_time"))
    op.create_index("ix_missions_due", "missions", ["world_id", "status", "due_us", "id"])
    op.create_index("ix_missions_city", "missions", ["world_id", "city_id", "started_us", "id"])
    op.create_index("ix_mission_army_active", "missions", ["world_id", "army_id"], unique=True,
                    postgresql_where=sa.text("status <> 'completed'"))


def downgrade() -> None:
    raise RuntimeError("Return/archive travelling armies before downgrade; use forward fixes")
