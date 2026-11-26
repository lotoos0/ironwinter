"""Private warning, actual raider forces and exactly-once city loss history."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("battle_bounds","battles",type_="check")
    op.create_check_constraint("battle_bounds","battles","game_us >= 0 AND kind IN ('development','pve','raid')")
    op.add_column("npc_camps",sa.Column("salvage",postgresql.JSONB(),nullable=False,server_default=sa.text("'{}'::jsonb")))
    op.create_table("npc_raids",
        sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("world_id",sa.Uuid(),nullable=False),
        sa.Column("city_id",sa.Uuid(),nullable=False),sa.Column("account_id",sa.Uuid(),nullable=False),
        sa.Column("sequence",sa.Integer(),nullable=False),sa.Column("phase",sa.String(16),nullable=False),
        sa.Column("changed_us",sa.BigInteger(),nullable=False),sa.Column("due_us",sa.BigInteger(),nullable=False),
        sa.Column("camp_id",sa.Uuid(),nullable=True),sa.Column("generation",sa.Integer(),nullable=True),
        sa.Column("origin",postgresql.JSONB(),nullable=False,server_default=sa.text("'{}'::jsonb")),
        sa.Column("units",postgresql.JSONB(),nullable=False,server_default=sa.text("'[]'::jsonb")),
        sa.Column("plan",postgresql.JSONB(),nullable=False,server_default=sa.text("'{}'::jsonb")),
        sa.Column("plan_hash",sa.String(64),nullable=True),
        sa.Column("supplies",postgresql.JSONB(),nullable=False,server_default=sa.text("'{}'::jsonb")),
        sa.Column("loot",postgresql.JSONB(),nullable=False,server_default=sa.text("'{}'::jsonb")),
        sa.Column("battle_id",sa.Uuid(),nullable=True),sa.Column("outcome",sa.String(24),nullable=False,server_default=""),
        sa.ForeignKeyConstraint(["world_id","city_id","account_id"],["cities.world_id","cities.id","cities.account_id"]),
        sa.ForeignKeyConstraint(["world_id","camp_id"],["npc_camps.world_id","npc_camps.id"]),
        sa.ForeignKeyConstraint(["world_id","battle_id"],["battles.world_id","battles.id"]),
        sa.UniqueConstraint("world_id","city_id","sequence"),
        sa.CheckConstraint("phase IN ('watching','warning','outbound','returning','completed')",name="raid_phase"),
        sa.CheckConstraint("sequence >= 0 AND due_us >= changed_us AND changed_us >= 0",name="raid_time"))
    op.create_index("ix_raids_due","npc_raids",["world_id","phase","due_us","id"])
    op.create_index("ix_raid_city_active","npc_raids",["world_id","city_id"],unique=True,postgresql_where=sa.text("phase <> 'completed'"))
    op.create_index("ix_raid_camp_active","npc_raids",["world_id","camp_id"],unique=True,postgresql_where=sa.text("phase <> 'completed' AND camp_id IS NOT NULL"))


def downgrade() -> None:
    raise RuntimeError("Raid forces and city loss history require forward fixes")
