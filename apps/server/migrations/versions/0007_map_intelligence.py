"""World-scoped city placement and timestamped private observations."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("city_positions",
        sa.Column("world_id", sa.Uuid(), primary_key=True), sa.Column("city_id", sa.Uuid(), primary_key=True),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("x", sa.Integer(), nullable=False), sa.Column("y", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["world_id", "city_id", "account_id"], ["cities.world_id", "cities.id", "cities.account_id"]),
        sa.UniqueConstraint("world_id", "x", "y"), sa.UniqueConstraint("world_id", "account_id"),
        sa.CheckConstraint("x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255", name="city_position_bounds"))
    op.create_table("map_observations",
        sa.Column("world_id", sa.Uuid(), primary_key=True), sa.Column("account_id", sa.Uuid(), primary_key=True),
        sa.Column("x", sa.Integer(), primary_key=True), sa.Column("y", sa.Integer(), primary_key=True),
        sa.Column("observed_us", sa.BigInteger(), nullable=False), sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.ForeignKeyConstraint(["world_id", "account_id"], ["world_memberships.world_id", "world_memberships.account_id"]),
        sa.CheckConstraint("x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255 AND observed_us >= 0", name="observation_bounds"))


def downgrade() -> None:
    raise RuntimeError("Archive world intelligence before downgrade; use forward fixes")
