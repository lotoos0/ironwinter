"""Immutable battle snapshots, ordered rounds and fractional building damage."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("plots", sa.Column("combat_residual", sa.BigInteger(), nullable=False, server_default="0"))
    op.create_check_constraint("plot_combat_residual", "plots",
        "combat_residual >= 0 AND combat_residual < 1000000000 AND (condition > 0 OR combat_residual = 0)")
    op.create_unique_constraint("uq_army_owner", "armies", ["world_id", "id", "city_id", "account_id"])
    op.create_table("battles",
        sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("world_id", sa.Uuid(), nullable=False),
        sa.Column("army_id", sa.Uuid(), nullable=False), sa.Column("city_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False), sa.Column("catalog_id", sa.String(64), sa.ForeignKey("catalog_versions.id"), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False), sa.Column("game_us", sa.BigInteger(), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False), sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False), sa.Column("result", postgresql.JSONB(), nullable=False),
        sa.Column("result_hash", sa.String(64), nullable=False), sa.Column("effects", postgresql.JSONB(), nullable=False),
        sa.ForeignKeyConstraint(["world_id", "army_id", "city_id", "account_id"],
                                ["armies.world_id", "armies.id", "armies.city_id", "armies.account_id"]),
        sa.UniqueConstraint("world_id", "id"),
        sa.CheckConstraint("game_us >= 0 AND kind = 'development'", name="battle_bounds"))
    op.create_index("ix_battles_owner_time", "battles", ["world_id", "account_id", "game_us", "id"])
    op.create_table("battle_rounds",
        sa.Column("world_id", sa.Uuid(), primary_key=True), sa.Column("battle_id", sa.Uuid(), primary_key=True),
        sa.Column("sequence", sa.Integer(), primary_key=True), sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.ForeignKeyConstraint(["world_id", "battle_id"], ["battles.world_id", "battles.id"]),
        sa.CheckConstraint("sequence BETWEEN 0 AND 12", name="battle_round_sequence"))


def downgrade() -> None:
    raise RuntimeError("Archive battle reports and fractional damage before a downgrade; use forward fixes")
