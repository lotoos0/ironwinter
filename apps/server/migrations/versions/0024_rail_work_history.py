"""Append-only owned rail work provenance, with honest legacy markers."""
from alembic import op
import sqlalchemy as sa

revision = '0024'
down_revision = '0023'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index('ix_jobs_world_city_kind', 'jobs', ['world_id', 'city_id', 'id', 'kind'], unique=True)
    op.create_table('rail_work_edges',
        sa.Column('world_id', sa.Uuid(), nullable=False), sa.Column('job_id', sa.Uuid(), nullable=False),
        sa.Column('ordinal', sa.Integer(), nullable=False),
        sa.Column('city_id', sa.Uuid(), nullable=False), sa.Column('account_id', sa.Uuid(), nullable=False),
        sa.Column('catalog_id', sa.String(64), nullable=False),
        sa.Column('job_kind', sa.String(20), nullable=False),
        sa.Column('snapshot_status', sa.String(24), nullable=False),
        sa.Column('track_id', sa.Uuid(), nullable=True),
        sa.Column('a_x', sa.Integer(), nullable=True), sa.Column('a_y', sa.Integer(), nullable=True),
        sa.Column('b_x', sa.Integer(), nullable=True), sa.Column('b_y', sa.Integer(), nullable=True),
        sa.Column('condition_before', sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint('world_id', 'job_id', 'ordinal'),
        sa.ForeignKeyConstraint(['world_id', 'city_id', 'account_id'],
                                ['cities.world_id', 'cities.id', 'cities.account_id']),
        sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        sa.ForeignKeyConstraint(['world_id', 'city_id', 'job_id', 'job_kind'],
                                ['jobs.world_id', 'jobs.city_id', 'jobs.id', 'jobs.kind']),
        sa.UniqueConstraint('world_id', 'job_id', 'track_id', name='uq_rail_work_track'),
        sa.CheckConstraint("ordinal BETWEEN 0 AND 63 AND job_kind IN ('rail','rail_repair')", name='rail_work_kind'),
        sa.CheckConstraint("(snapshot_status='legacy_unavailable' AND ordinal=0 AND track_id IS NULL "
            'AND a_x IS NULL AND a_y IS NULL AND b_x IS NULL AND b_y IS NULL AND condition_before IS NULL) '
            "OR (snapshot_status='recorded' AND track_id IS NOT NULL AND a_x IS NOT NULL AND a_y IS NOT NULL "
            'AND b_x IS NOT NULL AND b_y IS NOT NULL AND condition_before IS NOT NULL '
            'AND condition_before BETWEEN 0 AND 1000 AND a_x BETWEEN 0 AND 255 AND a_y BETWEEN 0 AND 255 '
            'AND b_x BETWEEN 0 AND 255 AND b_y BETWEEN 0 AND 255 AND abs(a_x-b_x)+abs(a_y-b_y)=1 '
            'AND (a_x<b_x OR (a_x=b_x AND a_y<b_y)))', name='rail_work_snapshot'),
    )
    op.create_index('ix_rail_work_owner', 'rail_work_edges', ['world_id', 'city_id', 'job_id'])
    # 0023 had no immutable mapping after completion/cancellation. Do not invent
    # geometry or reconstruct guessed repair membership from current track state.
    op.execute("""INSERT INTO rail_work_edges
        (world_id,job_id,ordinal,city_id,account_id,catalog_id,job_kind,snapshot_status)
        SELECT j.world_id,j.id,0,j.city_id,c.account_id,w.catalog_id,j.kind,'legacy_unavailable'
        FROM jobs j JOIN cities c ON c.id=j.city_id AND c.world_id=j.world_id
        JOIN worlds w ON w.id=j.world_id WHERE j.kind IN ('rail','rail_repair')""")
    op.execute("""CREATE FUNCTION protect_rail_work_history() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                RAISE EXCEPTION 'Rail work history is immutable';
            END IF;
            IF NEW.snapshot_status <> 'recorded' OR EXISTS (
                SELECT 1 FROM rail_work_edges WHERE world_id=NEW.world_id AND job_id=NEW.job_id
                AND snapshot_status='legacy_unavailable') THEN
                RAISE EXCEPTION 'Legacy rail provenance is migration-only';
            END IF;
            IF (SELECT status FROM jobs WHERE world_id=NEW.world_id AND city_id=NEW.city_id
                AND id=NEW.job_id AND kind=NEW.job_kind) IS DISTINCT FROM 'active' THEN
                RAISE EXCEPTION 'Rail history requires an active owned work order';
            END IF;
            RETURN NEW;
        END $$""")
    op.execute("""CREATE TRIGGER rail_work_history_immutable
        BEFORE INSERT OR UPDATE OR DELETE ON rail_work_edges
        FOR EACH ROW EXECUTE FUNCTION protect_rail_work_history()""")


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
