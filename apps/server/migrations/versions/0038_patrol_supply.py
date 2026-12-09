"""Physical stationary-patrol handovers, preserving existing courier receipts."""
from alembic import op
import sqlalchemy as sa

revision = '0038'
down_revision = '0037'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint('uq_patrol_supply_window', 'interception_patrols',
        ['world_id', 'mission_id', 'arrived_us', 'expires_us'])
    op.add_column('supply_deliveries', sa.Column('recipient_phase', sa.String(16), nullable=False, server_default='moving'))
    op.add_column('supply_deliveries', sa.Column('patrol_arrived_us', sa.BigInteger(), nullable=True))
    op.add_column('supply_deliveries', sa.Column('patrol_expires_us', sa.BigInteger(), nullable=True))
    op.create_foreign_key('fk_supply_patrol_window', 'supply_deliveries', 'interception_patrols',
        ['world_id', 'recipient_id', 'patrol_arrived_us', 'patrol_expires_us'],
        ['world_id', 'mission_id', 'arrived_us', 'expires_us'])
    op.create_check_constraint('supply_recipient_phase', 'supply_deliveries',
        "(recipient_phase='moving' AND patrol_arrived_us IS NULL AND patrol_expires_us IS NULL) OR "
        "(recipient_phase='patrol' AND recipient_kind='intercept' AND patrol_arrived_us IS NOT NULL "
        'AND patrol_expires_us IS NOT NULL AND 0<=patrol_arrived_us '
        'AND patrol_arrived_us<=meeting_us AND meeting_us<patrol_expires_us)')
    op.execute('''CREATE FUNCTION protect_patrol_supply_window() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE p interception_patrols%ROWTYPE; t missions%ROWTYPE; c missions%ROWTYPE; point JSONB;
        BEGIN
            IF TG_OP='UPDATE' AND ROW(OLD.world_id,OLD.recipient_id,OLD.recipient_phase,OLD.patrol_arrived_us,OLD.patrol_expires_us)
                IS DISTINCT FROM ROW(NEW.world_id,NEW.recipient_id,NEW.recipient_phase,NEW.patrol_arrived_us,NEW.patrol_expires_us)
            THEN RAISE EXCEPTION 'Courier recipient phase/window is immutable'; END IF;
            IF TG_OP='INSERT' AND NEW.recipient_phase='patrol' THEN
                PERFORM 1 FROM worlds WHERE id=NEW.world_id FOR UPDATE;
                SELECT * INTO p FROM interception_patrols WHERE world_id=NEW.world_id AND mission_id=NEW.recipient_id;
                IF NOT FOUND OR p.closed_us IS NOT NULL OR p.arrived_us IS NULL
                    OR ROW(p.arrived_us,p.expires_us) IS DISTINCT FROM ROW(NEW.patrol_arrived_us,NEW.patrol_expires_us)
                THEN RAISE EXCEPTION 'Courier patrol window is not active'; END IF;
                SELECT * INTO t FROM missions WHERE world_id=NEW.world_id AND id=NEW.recipient_id;
                SELECT * INTO c FROM missions WHERE world_id=NEW.world_id AND id=NEW.mission_id;
                point=(t.plan->'points')->t.step;
                IF t.kind<>'intercept' OR t.status<>'outbound' OR t.return_plan<>'{}'::JSONB
                    OR t.recall_requested_us IS NOT NULL OR t.step<>(t.plan->>'turn_index')::INTEGER
                    OR t.step<>NEW.recipient_step OR t.settled_us>c.started_us
                    OR c.started_us>=p.expires_us OR NEW.meeting_us<=c.started_us
                    OR NEW.recipient_plan_hash IS DISTINCT FROM t.plan_hash
                    OR point IS NULL OR (point->>0)::INTEGER<>NEW.x OR (point->>1)::INTEGER<>NEW.y
                THEN RAISE EXCEPTION 'Courier patrol rendezvous is not physical'; END IF;
            END IF;
            RETURN NEW;
        END $$''')
    op.execute('''CREATE TRIGGER patrol_supply_window BEFORE INSERT OR UPDATE ON supply_deliveries
        FOR EACH ROW EXECUTE FUNCTION protect_patrol_supply_window()''')


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
