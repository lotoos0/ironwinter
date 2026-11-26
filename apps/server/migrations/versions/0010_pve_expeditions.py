"""Observed-NPC expeditions, persistent reports and carried loot/provisions."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision="0010"
down_revision="0009"
branch_labels=None
depends_on=None


def upgrade() -> None:
    op.drop_constraint("mission_state","missions",type_="check")
    op.create_check_constraint("mission_state","missions","kind IN ('scout','expedition') AND status IN ('outbound','returning','completed')")
    for column in ("camp_id","battle_id"):
        op.add_column("missions",sa.Column(column,sa.Uuid(),nullable=True))
    op.create_foreign_key(None,"missions","npc_camps",["world_id","camp_id"],["world_id","id"])
    op.create_foreign_key(None,"missions","battles",["world_id","battle_id"],["world_id","id"])
    for column in ("loot","delivered","provisions"):
        op.add_column("missions",sa.Column(column,postgresql.JSONB(),nullable=False,server_default=sa.text("'{}'::jsonb")))
    op.add_column("missions",sa.Column("outcome",sa.String(24),nullable=False,server_default=""))
    op.drop_constraint("battle_bounds","battles",type_="check")
    op.create_check_constraint("battle_bounds","battles","game_us >= 0 AND kind IN ('development','pve')")


def downgrade() -> None:
    raise RuntimeError("Return/archive expeditions before downgrade; use forward fixes")
