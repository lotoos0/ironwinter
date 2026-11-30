"""Owned physical tracks and durable rail work."""
from alembic import op
import sqlalchemy as sa

revision = '0023'
down_revision = '0022'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index('ix_jobs_world_city_id', 'jobs', ['world_id', 'city_id', 'id'], unique=True)
    op.create_index('ix_jobs_active_rail', 'jobs', ['world_id', 'city_id', 'plot_number'], unique=True,
                    postgresql_where=sa.text("status = 'active' AND kind IN ('rail','rail_repair')"))
    op.drop_constraint('job_kind', 'jobs', type_='check')
    op.create_check_constraint('job_kind', 'jobs',
        "kind IN ('construction','repair','recruitment','research','rail','rail_repair')")
    op.create_table('rail_tracks',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('world_id', sa.Uuid(), nullable=False),
        sa.Column('city_id', sa.Uuid(), nullable=False),
        sa.Column('account_id', sa.Uuid(), nullable=False),
        sa.Column('catalog_id', sa.String(64), nullable=False),
        sa.Column('a_x', sa.Integer(), nullable=False), sa.Column('a_y', sa.Integer(), nullable=False),
        sa.Column('b_x', sa.Integer(), nullable=False), sa.Column('b_y', sa.Integer(), nullable=False),
        sa.Column('condition', sa.Integer(), nullable=False),
        sa.Column('created_us', sa.BigInteger(), nullable=False),
        sa.Column('commissioned_us', sa.BigInteger(), nullable=True),
        sa.Column('job_id', sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['world_id', 'city_id', 'account_id'],
                                ['cities.world_id', 'cities.id', 'cities.account_id']),
        sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        sa.ForeignKeyConstraint(['world_id', 'city_id', 'job_id'], ['jobs.world_id', 'jobs.city_id', 'jobs.id']),
        sa.UniqueConstraint('world_id', 'a_x', 'a_y', 'b_x', 'b_y', name='uq_rail_physical_edge'),
        sa.UniqueConstraint('world_id', 'id', name='uq_rail_world_id'),
        sa.CheckConstraint('a_x BETWEEN 0 AND 255 AND a_y BETWEEN 0 AND 255 '
            'AND b_x BETWEEN 0 AND 255 AND b_y BETWEEN 0 AND 255 '
            'AND abs(a_x-b_x)+abs(a_y-b_y)=1 AND (a_x<b_x OR (a_x=b_x AND a_y<b_y))', name='rail_edge_geometry'),
        sa.CheckConstraint('condition BETWEEN 0 AND 1000 AND created_us>=0', name='rail_condition'),
        sa.CheckConstraint('(commissioned_us IS NULL AND job_id IS NOT NULL AND condition=0) '
            'OR (commissioned_us IS NOT NULL AND commissioned_us>=created_us)', name='rail_commissioning'),
    )
    op.create_index('ix_rail_owner', 'rail_tracks', ['world_id', 'city_id', 'id'])
    op.create_index('ix_rail_job', 'rail_tracks', ['world_id', 'job_id'])


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
