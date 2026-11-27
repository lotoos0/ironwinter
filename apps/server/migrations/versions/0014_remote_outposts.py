"""World-scoped remote stock and durable production budgets; no legacy data rewrite."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("outposts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("world_id", sa.Uuid(), nullable=False),
        sa.Column("city_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("catalog_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("x", sa.Integer(), nullable=False),
        sa.Column("y", sa.Integer(), nullable=False),
        sa.Column("region", sa.Integer(), nullable=False),
        sa.Column("deposit", sa.String(16), nullable=True),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("crew", sa.Integer(), nullable=False),
        sa.Column("created_us", sa.BigInteger(), nullable=False),
        sa.Column("settled_us", sa.BigInteger(), nullable=False),
        sa.Column("stocks", postgresql.JSONB(), nullable=False),
        sa.Column("budget", postgresql.JSONB(), nullable=False),
        sa.ForeignKeyConstraint(["world_id", "city_id", "account_id"],
                                ["cities.world_id", "cities.id", "cities.account_id"]),
        sa.ForeignKeyConstraint(["world_id", "catalog_id"], ["worlds.id", "worlds.catalog_id"]),
        sa.UniqueConstraint("world_id", "id"), sa.UniqueConstraint("world_id", "x", "y"),
        sa.CheckConstraint("x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255 AND region BETWEEN 0 AND 63", name="outpost_coordinates"),
        sa.CheckConstraint("level BETWEEN 1 AND 20 AND crew BETWEEN 1 AND 10", name="outpost_crew_level"),
        sa.CheckConstraint("created_us >= 0 AND settled_us >= created_us", name="outpost_time"),
        sa.CheckConstraint("kind IN ('mining','oil','military','logistics','research','thermal')", name="outpost_kind"),
        sa.CheckConstraint("deposit IS NULL OR deposit IN ('coal','ore','oil','food')", name="outpost_deposit"))
    op.create_index("ix_outposts_owner", "outposts", ["world_id", "account_id", "id"])
    op.create_index("ix_outposts_due", "outposts", ["world_id", "settled_us", "id"])
    op.create_table("outpost_ledger",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("world_id", sa.Uuid(), nullable=False),
        sa.Column("outpost_id", sa.Uuid(), nullable=False),
        sa.Column("resource", sa.String(16), nullable=False),
        sa.Column("delta", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("correlation_id", sa.Uuid(), nullable=False),
        sa.Column("game_us", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["world_id", "outpost_id"], ["outposts.world_id", "outposts.id"]),
        sa.CheckConstraint("game_us >= 0", name="outpost_ledger_time"),
        sa.CheckConstraint("resource IN ('coal','oil','ore','steel','fuel','food','components','credits')", name="outpost_ledger_resource"))
    op.create_index("ix_outpost_ledger_time", "outpost_ledger", ["world_id", "outpost_id", "game_us", "id"])


def downgrade() -> None:
    raise RuntimeError("Outpost history requires forward fixes")
