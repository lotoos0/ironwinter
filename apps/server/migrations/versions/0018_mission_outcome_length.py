"""Keep explicit remote-operation outcomes without truncating durable events."""
from alembic import op
import sqlalchemy as sa

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("missions", "outcome", existing_type=sa.String(24), type_=sa.String(32),
                    existing_nullable=False, existing_server_default="")


def downgrade() -> None:
    raise RuntimeError("Stored operation outcomes require forward fixes")
