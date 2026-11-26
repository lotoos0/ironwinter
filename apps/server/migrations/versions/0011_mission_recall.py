"""Preserve dispatch plans and persist boundary-triggered recall routes."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("missions", sa.Column("recall_requested_us", sa.BigInteger(), nullable=True))
    op.add_column("missions", sa.Column("recalled_us", sa.BigInteger(), nullable=True))
    op.add_column("missions", sa.Column("return_plan", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")))
    op.add_column("missions", sa.Column("return_plan_hash", sa.String(64), nullable=True))


def downgrade() -> None:
    raise RuntimeError("Recall routes are durable history; use forward fixes")
