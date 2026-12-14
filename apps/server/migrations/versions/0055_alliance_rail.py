"""Bind explicit rail access to membership without changing retained permits."""
import sqlalchemy as sa
from alembic import op

revision = '0055'
down_revision = '0054'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('alliance_rail_grants',
        sa.Column('permit_id', sa.Uuid(), primary_key=True),
        sa.Column('world_id', sa.Uuid(), nullable=False),
        sa.Column('alliance_id', sa.Uuid(), nullable=False),
        sa.Column('roster_revision', sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(['permit_id'], ['rail_permits.id']),
        sa.ForeignKeyConstraint(['world_id', 'alliance_id', 'roster_revision'],
            ['alliance_events.world_id', 'alliance_events.alliance_id', 'alliance_events.revision']))
    op.execute("""CREATE FUNCTION verify_alliance_rail() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'Immutable alliance rail grant'; END IF;
        IF NOT EXISTS (SELECT 1 FROM rail_permits p JOIN world_clocks c USING (world_id)
            JOIN alliances a ON a.world_id=p.world_id AND a.id=NEW.alliance_id
            WHERE p.id=NEW.permit_id AND p.world_id=NEW.world_id AND p.allowed
              AND p.revision=c.revision AND a.revision=NEW.roster_revision AND NOT a.disbanded
              AND (SELECT count(*) FROM alliance_members m WHERE m.world_id=p.world_id
                   AND m.alliance_id=a.id AND m.city_id IN (p.owner_city_id,p.beneficiary_city_id))=2)
        THEN RAISE EXCEPTION 'Invalid alliance rail grant'; END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER alliance_rail_history BEFORE INSERT OR UPDATE OR DELETE
        ON alliance_rail_grants FOR EACH ROW EXECUTE FUNCTION verify_alliance_rail()""")


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve alliance rail history')
