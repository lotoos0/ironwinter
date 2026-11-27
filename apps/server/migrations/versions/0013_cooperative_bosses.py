"""Generation-scoped boss contributions and physical reward collection."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("camp_state","npc_camps",type_="check")
    op.create_check_constraint("camp_state","npc_camps","kind IN ('raider_camp','abandoned_depot','automaton_site','industrial_colossus') AND phase IN ('active','ruins')")
    op.create_table("boss_contributions",
        sa.Column("world_id",sa.Uuid(),primary_key=True),sa.Column("camp_id",sa.Uuid(),primary_key=True),
        sa.Column("generation",sa.Integer(),primary_key=True),sa.Column("account_id",sa.Uuid(),primary_key=True),
        sa.Column("damage_milli",sa.BigInteger(),nullable=False),
        sa.ForeignKeyConstraint(["world_id","camp_id"],["npc_camps.world_id","npc_camps.id"]),
        sa.ForeignKeyConstraint(["world_id","account_id"],["world_memberships.world_id","world_memberships.account_id"]),
        sa.CheckConstraint("generation >= 0 AND damage_milli > 0",name="boss_contribution_bounds"))
    op.create_table("boss_rewards",
        sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("world_id",sa.Uuid(),nullable=False),
        sa.Column("camp_id",sa.Uuid(),nullable=False),sa.Column("generation",sa.Integer(),nullable=False),
        sa.Column("account_id",sa.Uuid(),nullable=False),sa.Column("created_us",sa.BigInteger(),nullable=False),
        sa.Column("expires_us",sa.BigInteger(),nullable=False),sa.Column("original",postgresql.JSONB(),nullable=False),
        sa.Column("remaining",postgresql.JSONB(),nullable=False),sa.Column("algorithm",sa.String(24),nullable=False),
        sa.ForeignKeyConstraint(["world_id","camp_id","generation","account_id"],
            ["boss_contributions.world_id","boss_contributions.camp_id","boss_contributions.generation","boss_contributions.account_id"]),
        sa.UniqueConstraint("world_id","id"),sa.UniqueConstraint("world_id","camp_id","generation","account_id"),
        sa.CheckConstraint("created_us >= 0 AND expires_us > created_us",name="boss_reward_time"))
    op.add_column("missions",sa.Column("boss_reward_id",sa.Uuid(),nullable=True))
    op.create_index("ix_boss_rewards_owner","boss_rewards",["world_id","account_id","created_us","id"])
    op.create_foreign_key(None,"missions","boss_rewards",["world_id","boss_reward_id"],["world_id","id"])
    op.drop_constraint("mission_state","missions",type_="check")
    op.create_check_constraint("mission_state","missions","kind IN ('scout','expedition','boss_claim') AND status IN ('outbound','returning','completed')")


def downgrade() -> None:
    raise RuntimeError("Boss effort and reward history require forward fixes")
