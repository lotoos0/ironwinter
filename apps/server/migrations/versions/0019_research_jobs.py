"""Independent durable research queue without changing existing work histories."""
from alembic import op
import sqlalchemy as sa

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("technology", sa.String(40), nullable=True))
    op.drop_constraint("job_kind", "jobs", type_="check")
    op.create_check_constraint("job_kind", "jobs", "kind IN ('construction','repair','recruitment','research')")
    op.create_check_constraint("job_technology_fields", "jobs",
        "(kind = 'research' AND technology IS NOT NULL) OR (kind <> 'research' AND technology IS NULL)")
    op.drop_index("ix_jobs_active_plot", table_name="jobs")
    op.create_index("ix_jobs_active_plot", "jobs", ["world_id", "city_id", "plot_number"], unique=True,
        postgresql_where=sa.text("status = 'active' AND kind IN ('construction','repair')"))
    op.create_index("ix_jobs_active_research", "jobs", ["world_id", "city_id"], unique=True,
        postgresql_where=sa.text("status = 'active' AND kind = 'research'"))
    op.create_index("ix_jobs_technology", "jobs", ["world_id", "city_id", "technology"], unique=True,
        postgresql_where=sa.text("kind = 'research' AND status IN ('active','completed')"))


def downgrade() -> None:
    raise RuntimeError("Research history requires a forward migration")
