"""Durable physical patrol windows; public interception remains disabled."""
from alembic import op

revision = '0036'
down_revision = '0035'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute('''CREATE TABLE interception_patrols (
        world_id UUID NOT NULL, mission_id UUID NOT NULL, arrived_us BIGINT, expires_us BIGINT,
        closed_us BIGINT, outcome VARCHAR(24), PRIMARY KEY(world_id,mission_id),
        FOREIGN KEY(world_id,mission_id) REFERENCES interception_orders(world_id,mission_id),
        CONSTRAINT patrol_window CHECK ((arrived_us IS NULL AND expires_us IS NULL) OR
            (arrived_us IS NOT NULL AND expires_us IS NOT NULL AND arrived_us>=0 AND expires_us>=arrived_us)),
        CONSTRAINT patrol_resolution CHECK ((closed_us IS NULL AND outcome IS NULL) OR
            (closed_us IS NOT NULL AND outcome IS NOT NULL AND closed_us>=0
             AND outcome IN ('missed','blocked','recalled','lost')
             AND (arrived_us IS NULL OR closed_us BETWEEN arrived_us AND expires_us)
             AND (outcome IN ('recalled','lost') OR arrived_us IS NOT NULL))))''')
    op.create_check_constraint('patrol_missed_deadline', 'interception_patrols',
        "outcome IS DISTINCT FROM 'missed' OR closed_us=expires_us")
    op.execute('''CREATE FUNCTION protect_interception_patrol() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE m missions%ROWTYPE; o interception_orders%ROWTYPE;
        BEGIN
            IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Interception patrol history is immutable'; END IF;
            PERFORM 1 FROM worlds WHERE id=NEW.world_id FOR UPDATE;
            IF TG_OP='INSERT' THEN
                IF NEW.arrived_us IS NOT NULL OR NEW.expires_us IS NOT NULL OR NEW.closed_us IS NOT NULL OR NEW.outcome IS NOT NULL
                THEN RAISE EXCEPTION 'Interception patrol must start pending'; END IF;
                RETURN NEW;
            END IF;
            IF OLD.closed_us IS NOT NULL THEN RAISE EXCEPTION 'Interception patrol resolution is immutable'; END IF;
            IF ROW(OLD.world_id,OLD.mission_id) IS DISTINCT FROM ROW(NEW.world_id,NEW.mission_id)
            THEN RAISE EXCEPTION 'Interception patrol identity is immutable'; END IF;
            IF OLD.arrived_us IS NOT NULL AND ROW(OLD.arrived_us,OLD.expires_us) IS DISTINCT FROM ROW(NEW.arrived_us,NEW.expires_us)
            THEN RAISE EXCEPTION 'Interception patrol cannot be extended'; END IF;
            SELECT * INTO o FROM interception_orders WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
            SELECT * INTO m FROM missions WHERE world_id=NEW.world_id AND id=NEW.mission_id;
            IF OLD.arrived_us IS NULL AND NEW.arrived_us IS NOT NULL AND
                (m.settled_us<>NEW.arrived_us OR m.step<>(m.plan->>'turn_index')::INTEGER
                 OR m.return_plan<>'{}'::JSONB OR m.status<>'outbound'
                 OR NEW.expires_us IS DISTINCT FROM NEW.arrived_us+o.patrol_seconds::BIGINT*1000000)
            THEN RAISE EXCEPTION 'Interception patrol did not physically arrive with its paid window'; END IF;
            IF NEW.closed_us IS NOT NULL AND (m.settled_us<>NEW.closed_us OR NEW.closed_us<o.issued_us)
            THEN RAISE EXCEPTION 'Interception patrol closure skipped its physical boundary'; END IF;
            RETURN NEW;
        END $$''')
    op.execute('''CREATE TRIGGER interception_patrol_immutable BEFORE INSERT OR UPDATE OR DELETE ON interception_patrols
        FOR EACH ROW EXECUTE FUNCTION protect_interception_patrol()''')


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
