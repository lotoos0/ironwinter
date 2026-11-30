"""Physical expedition equipment remains with its world-scoped mission until return."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("missions", sa.Column("equipment_cargo", postgresql.JSONB(),
        nullable=False, server_default=sa.text("'{}'::jsonb")))
    op.create_check_constraint("mission_equipment_cargo", "missions",
                               "jsonb_typeof(equipment_cargo) = 'object'")


def downgrade() -> None:
    raise RuntimeError("Physical equipment histories require a forward migration")
