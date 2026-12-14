"""Archive season results once per world."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = '0060'
down_revision = '0059'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'final_standings',
        sa.Column('world_id', sa.Uuid(), sa.ForeignKey('world_seasons.world_id'), primary_key=True),
        sa.Column('ended_us', sa.BigInteger(), nullable=False),
        sa.Column('cities', JSONB(), nullable=False),
        sa.Column('alliances', JSONB(), nullable=False),
        sa.CheckConstraint('ended_us > 0'),
    )
    op.execute("""CREATE FUNCTION reject_final_standings_change() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Immutable season standings'; END $$""")
    op.execute("""CREATE TRIGGER final_standings_immutable BEFORE UPDATE OR DELETE ON final_standings
        FOR EACH ROW EXECUTE FUNCTION reject_final_standings_change()""")


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve archived standings')
