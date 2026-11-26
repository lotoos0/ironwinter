"""World-scoped armies, conserved unit ledger and recruitment work."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint("uq_city_owner", "cities", ["world_id", "id", "account_id"])
    op.create_table("armies",
        sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("world_id", sa.Uuid(), nullable=False),
        sa.Column("city_id", sa.Uuid(), nullable=False), sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(64), nullable=False), sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="stationed"),
        sa.ForeignKeyConstraint(["world_id", "city_id", "account_id"], ["cities.world_id", "cities.id", "cities.account_id"]),
        sa.UniqueConstraint("world_id", "id"),
        sa.CheckConstraint("kind IN ('garrison','field')", name="army_kind"),
        sa.CheckConstraint("status IN ('stationed','deployed')", name="army_status"))
    op.create_index("ix_armies_city", "armies", ["world_id", "city_id", "id"])
    op.create_index("ix_army_garrison", "armies", ["world_id", "city_id"], unique=True, postgresql_where=sa.text("kind = 'garrison'"))
    op.create_table("unit_stacks",
        sa.Column("world_id", sa.Uuid(), primary_key=True), sa.Column("army_id", sa.Uuid(), primary_key=True),
        sa.Column("unit", sa.String(40), primary_key=True), sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("wound_milli", sa.BigInteger(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["world_id", "army_id"], ["armies.world_id", "armies.id"]),
        sa.CheckConstraint("count BETWEEN 0 AND 1000000", name="unit_stack_count"),
        sa.CheckConstraint("wound_milli >= 0 AND (count > 0 OR wound_milli = 0)", name="unit_stack_wound"))
    op.create_table("unit_ledger",
        sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("world_id", sa.Uuid(), nullable=False),
        sa.Column("army_id", sa.Uuid(), nullable=False), sa.Column("unit", sa.String(40), nullable=False),
        sa.Column("delta", sa.Integer(), nullable=False), sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("correlation_id", sa.Uuid(), nullable=False), sa.Column("game_us", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["world_id", "army_id", "unit"], ["unit_stacks.world_id", "unit_stacks.army_id", "unit_stacks.unit"]),
        sa.CheckConstraint("delta <> 0 AND game_us >= 0", name="unit_ledger_bounds"))
    op.create_index("ix_unit_ledger_army_time", "unit_ledger", ["world_id", "army_id", "game_us", "id"])
    op.add_column("jobs", sa.Column("unit", sa.String(40), nullable=True))
    op.add_column("jobs", sa.Column("unit_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("jobs", sa.Column("reserved_manpower", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("jobs", sa.Column("work_residual", sa.BigInteger(), nullable=False, server_default="0"))
    op.drop_constraint("job_kind", "jobs", type_="check")
    op.create_check_constraint("job_kind", "jobs", "kind IN ('construction','repair','recruitment')")
    op.create_check_constraint("job_work_residual", "jobs", "work_residual >= 0 AND work_residual < 1000000000")
    op.create_check_constraint("job_recruitment_fields", "jobs",
        "(kind = 'recruitment' AND unit IS NOT NULL AND unit_count BETWEEN 1 AND 1000 AND reserved_manpower > 0)"
        " OR (kind <> 'recruitment' AND unit IS NULL AND unit_count = 0 AND reserved_manpower = 0)")
    op.drop_index("ix_jobs_active_plot", table_name="jobs")
    op.create_index("ix_jobs_active_plot", "jobs", ["world_id", "city_id", "plot_number"], unique=True,
                    postgresql_where=sa.text("status = 'active' AND kind <> 'recruitment'"))
    op.create_index("ix_jobs_active_recruitment", "jobs", ["world_id", "city_id", "plot_number"], unique=True,
                    postgresql_where=sa.text("status = 'active' AND kind = 'recruitment'"))


def downgrade() -> None:
    raise RuntimeError("Archive military units and recruitment before a downgrade; use forward fixes")
