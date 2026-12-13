"""alliance_observations"""
from alembic import op
import sqlalchemy as sa


revision = '0053'
down_revision = '0052'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('alliance_observations',
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('sender_id', sa.Uuid(), nullable=False),
    sa.Column('recipient_id', sa.Uuid(), nullable=False),
    sa.Column('alliance_id', sa.Uuid(), nullable=False),
    sa.Column('account_id', sa.Uuid(), nullable=False),
    sa.Column('revision', sa.BigInteger(), nullable=False),
    sa.Column('x', sa.Integer(), nullable=False),
    sa.Column('y', sa.Integer(), nullable=False),
    sa.Column('observed_us', sa.BigInteger(), nullable=False),
    sa.Column('shared_us', sa.BigInteger(), nullable=False),
    sa.Column('terrain', sa.String(length=64), nullable=False),
    sa.Column('resource', sa.String(length=64), nullable=True),
    sa.Column('city_name', sa.String(length=64), nullable=True),
    sa.Column('camp_kind', sa.String(length=64), nullable=True),
    sa.Column('outpost_name', sa.String(length=64), nullable=True),
    sa.CheckConstraint('sender_id <> recipient_id AND observed_us >= 0 AND shared_us >= observed_us AND revision > 0'),
    sa.ForeignKeyConstraint(['world_id', 'account_id', 'x', 'y'], ['map_observations.world_id', 'map_observations.account_id', 'map_observations.x', 'map_observations.y'], ),
    sa.ForeignKeyConstraint(['world_id', 'alliance_id', 'recipient_id'], ['alliance_members.world_id', 'alliance_members.alliance_id', 'alliance_members.city_id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['world_id', 'alliance_id', 'sender_id'], ['alliance_members.world_id', 'alliance_members.alliance_id', 'alliance_members.city_id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['world_id', 'sender_id', 'account_id'], ['cities.world_id', 'cities.id', 'cities.account_id'], ),
    sa.PrimaryKeyConstraint('world_id', 'sender_id', 'recipient_id')
    )
    op.create_index('ix_alliance_intel_recipient', 'alliance_observations', ['world_id', 'recipient_id', 'sender_id'], unique=False)
    op.execute("""CREATE FUNCTION verify_alliance_observation() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM map_observations o JOIN world_clocks c USING (world_id)
            WHERE o.world_id=NEW.world_id AND o.account_id=NEW.account_id
              AND o.x=NEW.x AND o.y=NEW.y AND o.observed_us=NEW.observed_us
              AND c.revision=NEW.revision
              AND o.payload->>'terrain'=NEW.terrain
              AND (o.payload->>'resource') IS NOT DISTINCT FROM NEW.resource
              AND (o.payload->'city'->>'name') IS NOT DISTINCT FROM NEW.city_name
              AND (o.payload->'camp'->>'kind') IS NOT DISTINCT FROM NEW.camp_kind
              AND (o.payload->'outpost'->>'name') IS NOT DISTINCT FROM NEW.outpost_name) THEN
            RAISE EXCEPTION 'Invalid alliance observation';
        END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER validate_alliance_observation BEFORE INSERT OR UPDATE
        ON alliance_observations FOR EACH ROW EXECUTE FUNCTION verify_alliance_observation()""")


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve shared observations')
