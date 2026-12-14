"""Alliance coordination links to real city attacks."""
import sqlalchemy as sa
from alembic import op

revision = '0056'
down_revision = '0055'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('alliance_attack_waves',
        sa.Column('world_id', sa.Uuid(), primary_key=True),
        sa.Column('mission_id', sa.Uuid(), primary_key=True),
        sa.Column('operation_id', sa.Uuid(), nullable=False),
        sa.Column('alliance_id', sa.Uuid(), nullable=False),
        sa.Column('roster_revision', sa.BigInteger(), nullable=False),
        sa.Column('city_id', sa.Uuid(), nullable=False),
        sa.Column('target_id', sa.Uuid(), nullable=False),
        sa.Column('is_lead', sa.Boolean(), nullable=False),
        sa.Column('arrival_us', sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(['world_id', 'mission_id'], ['city_attacks.world_id', 'city_attacks.mission_id']),
        sa.ForeignKeyConstraint(['world_id', 'alliance_id', 'roster_revision'],
            ['alliance_events.world_id', 'alliance_events.alliance_id', 'alliance_events.revision']),
        sa.UniqueConstraint('world_id', 'operation_id', 'city_id', name='uq_wave_city'),
        sa.CheckConstraint('arrival_us > 0 AND city_id <> target_id'))
    op.create_index('ix_wave_target', 'alliance_attack_waves',
        ['world_id', 'alliance_id', 'roster_revision', 'target_id', 'is_lead', 'arrival_us'])
    op.execute("""CREATE FUNCTION verify_attack_wave() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'Immutable attack wave'; END IF;
        IF NOT EXISTS (SELECT 1 FROM city_attacks c JOIN alliances a ON a.world_id=c.world_id
            JOIN alliance_members m ON m.world_id=a.world_id AND m.alliance_id=a.id
            WHERE c.world_id=NEW.world_id AND c.mission_id=NEW.mission_id AND c.city_id=NEW.city_id
              AND c.target_city_id=NEW.target_id AND c.settled_us IS NULL AND c.issued_us<NEW.arrival_us
              AND a.id=NEW.alliance_id AND a.revision=NEW.roster_revision AND NOT a.disbanded
              AND m.city_id=NEW.city_id AND (NOT NEW.is_lead OR m.officer OR a.leader_id=NEW.city_id))
        THEN RAISE EXCEPTION 'Invalid attack wave'; END IF;
        IF NEW.is_lead THEN
            IF EXISTS (SELECT 1 FROM alliance_attack_waves WHERE world_id=NEW.world_id
                AND operation_id=NEW.operation_id) THEN RAISE EXCEPTION 'Duplicate operation'; END IF;
        ELSIF NOT EXISTS (SELECT 1 FROM alliance_attack_waves w
            WHERE w.world_id=NEW.world_id AND w.operation_id=NEW.operation_id AND w.is_lead
              AND w.alliance_id=NEW.alliance_id AND w.roster_revision=NEW.roster_revision
              AND w.target_id=NEW.target_id) THEN RAISE EXCEPTION 'Invalid operation'; END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER attack_wave_history BEFORE INSERT OR UPDATE OR DELETE
        ON alliance_attack_waves FOR EACH ROW EXECUTE FUNCTION verify_attack_wave()""")


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve operation history')
