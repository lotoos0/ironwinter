"""Versioned world-scoped NPC populations and their durable lifecycle queue."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("npc_camps",
        sa.Column("id",sa.Uuid(),primary_key=True),
        sa.Column("world_id",sa.Uuid(),sa.ForeignKey("worlds.id"),nullable=False),
        sa.Column("kind",sa.String(32),nullable=False),sa.Column("x",sa.Integer(),nullable=False),sa.Column("y",sa.Integer(),nullable=False),
        sa.Column("phase",sa.String(16),nullable=False),sa.Column("stage",sa.Integer(),nullable=False),sa.Column("generation",sa.Integer(),nullable=False),
        sa.Column("changed_us",sa.BigInteger(),nullable=False),sa.Column("next_us",sa.BigInteger(),nullable=True),
        sa.Column("units",postgresql.JSONB(),nullable=False),sa.Column("loot",postgresql.JSONB(),nullable=False),
        sa.UniqueConstraint("world_id","id"),sa.UniqueConstraint("world_id","x","y"),
        sa.CheckConstraint("kind IN ('raider_camp','abandoned_depot','automaton_site') AND phase IN ('active','ruins')",name="camp_state"),
        sa.CheckConstraint("x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255 AND stage BETWEEN 1 AND 10 AND generation >= 0",name="camp_bounds"),
        sa.CheckConstraint("changed_us >= 0 AND (next_us IS NULL OR next_us > changed_us)",name="camp_time"))
    op.create_index("ix_camps_world_due","npc_camps",["world_id","next_us","id"])


def downgrade() -> None:
    raise RuntimeError("Archive NPC populations before downgrade; use forward fixes")
