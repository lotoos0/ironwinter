"""Durable survival checkpoints, fixed-point residuals and regional weather."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cities", sa.Column("region", sa.Integer(), nullable=False, server_default="0"))
    op.create_check_constraint("city_region", "cities", "region BETWEEN 0 AND 63")
    op.add_column("plots", sa.Column("condition", sa.Integer(), nullable=False, server_default="1000"))
    op.add_column("plots", sa.Column("condition_accumulator", sa.BigInteger(), nullable=False, server_default="0"))
    op.create_check_constraint("plot_condition", "plots", "condition BETWEEN 0 AND 1000")
    op.add_column("resource_balances", sa.Column("residual", sa.BigInteger(), nullable=False, server_default="0"))
    op.create_check_constraint("balance_residual", "resource_balances", "residual >= 0 AND residual < 3600000000000000000")
    op.add_column("jobs", sa.Column("kind", sa.String(20), nullable=False, server_default="construction"))
    op.add_column("jobs", sa.Column("remaining_work_us", sa.BigInteger(), nullable=True))
    op.add_column("jobs", sa.Column("paused_reason", sa.String(32), nullable=True))
    op.create_check_constraint("job_kind", "jobs", "kind IN ('construction','repair')")
    op.create_check_constraint("job_work", "jobs", "remaining_work_us IS NULL OR remaining_work_us >= 0")
    # The referenced composite key must exist before the checkpoint table is created.
    op.create_unique_constraint("uq_world_catalog", "worlds", ["id", "catalog_id"])
    op.create_table("economy_checkpoints",
        sa.Column("world_id", sa.Uuid(), primary_key=True),
        sa.Column("city_id", sa.Uuid(), primary_key=True),
        sa.Column("catalog_id", sa.String(64), nullable=False),
        sa.Column("settled_us", sa.BigInteger(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.ForeignKeyConstraint(["world_id", "city_id"], ["cities.world_id", "cities.id"]),
        sa.ForeignKeyConstraint(["world_id", "catalog_id"], ["worlds.id", "worlds.catalog_id"]),
        sa.CheckConstraint("settled_us >= 0", name="economy_time"))
    op.create_index("ix_economy_catchup", "economy_checkpoints", ["world_id", "settled_us", "city_id"])
    op.create_table("workforce_priorities",
        sa.Column("world_id", sa.Uuid(), primary_key=True),
        sa.Column("city_id", sa.Uuid(), primary_key=True),
        sa.Column("sector", sa.String(20), primary_key=True),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["world_id", "city_id"], ["cities.world_id", "cities.id"]),
        sa.UniqueConstraint("world_id", "city_id", "priority", name="uq_workforce_priority", deferrable=True, initially="DEFERRED"),
        sa.CheckConstraint("priority BETWEEN 0 AND 5", name="workforce_priority_bounds"),
        sa.CheckConstraint("sector IN ('heating','food','extraction','industry','civic','construction')", name="workforce_sector"))
    op.create_table("weather_regions",
        sa.Column("world_id", sa.Uuid(), sa.ForeignKey("worlds.id"), primary_key=True),
        sa.Column("region", sa.Integer(), primary_key=True),
        sa.Column("observed_us", sa.BigInteger(), nullable=False),
        sa.Column("temperature", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("forecast", postgresql.JSONB(), nullable=False),
        sa.CheckConstraint("region BETWEEN 0 AND 63", name="weather_region_bounds"),
        sa.CheckConstraint("temperature BETWEEN -100 AND 20", name="weather_temperature_bounds"))
    op.create_table("weather_fronts",
        sa.Column("world_id", sa.Uuid(), sa.ForeignKey("worlds.id"), primary_key=True),
        sa.Column("number", sa.Integer(), primary_key=True),
        sa.Column("valid_from_us", sa.BigInteger(), nullable=False),
        sa.Column("x", sa.Integer(), nullable=False), sa.Column("y", sa.Integer(), nullable=False),
        sa.Column("radius", sa.Integer(), nullable=False), sa.Column("cooling", sa.Integer(), nullable=False),
        sa.CheckConstraint("number BETWEEN 0 AND 3 AND x BETWEEN 0 AND 7 AND y BETWEEN 0 AND 7", name="weather_front_bounds"),
        sa.CheckConstraint("radius BETWEEN 1 AND 2 AND cooling BETWEEN 0 AND 80", name="weather_front_shape"))


def downgrade() -> None:
    raise RuntimeError("Archive survival state with operator approval before a downgrade; use forward fixes")
