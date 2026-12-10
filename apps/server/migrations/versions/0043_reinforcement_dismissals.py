"""Recipient-owned immutable selective dismissal; retained worlds stay unchanged."""
from alembic import op

revision = '0043'
down_revision = '0042'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint('reinforcement_station_close', 'reinforcement_stations', type_='check')
    op.execute('''ALTER TABLE reinforcement_stations ADD CONSTRAINT reinforcement_station_close CHECK(
        (closed_us IS NULL AND outcome IS NULL) OR
        (closed_us IS NOT NULL AND outcome IS NOT NULL AND closed_us>=0
        AND outcome IN ('expired','blocked','recalled','lost','dismissed')
        AND (arrived_us IS NULL OR closed_us BETWEEN arrived_us AND expires_us)))''')
    op.execute('''CREATE TABLE reinforcement_dismissals (
        world_id UUID NOT NULL, mission_id UUID NOT NULL, recipient_city_id UUID NOT NULL,
        recipient_account_id UUID NOT NULL, issued_us BIGINT NOT NULL, revision BIGINT NOT NULL,
        PRIMARY KEY(world_id,mission_id),
        FOREIGN KEY(world_id,mission_id) REFERENCES reinforcement_orders(world_id,mission_id),
        FOREIGN KEY(world_id,recipient_city_id,recipient_account_id)
            REFERENCES cities(world_id,id,account_id),
        CONSTRAINT reinforcement_dismissal_bounds CHECK(issued_us>=0 AND revision>=0),
        CONSTRAINT uq_reinforcement_dismissal_revision UNIQUE(world_id,revision)
    )''')
    op.execute('''CREATE FUNCTION validate_reinforcement_dismissal() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE o RECORD; m RECORD; s RECORD; r BIGINT;
    BEGIN
        IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Reinforcement dismissal is immutable'; END IF;
        SELECT * INTO o FROM reinforcement_orders WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
        SELECT * INTO m FROM missions WHERE world_id=NEW.world_id AND id=NEW.mission_id;
        SELECT * INTO s FROM reinforcement_stations WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
        SELECT revision INTO r FROM world_clocks WHERE world_id=NEW.world_id;
        IF o.mission_id IS NULL OR s.mission_id IS NULL OR m.id IS NULL
            OR (NEW.recipient_city_id,NEW.recipient_account_id) IS DISTINCT FROM
                (o.recipient_city_id,o.recipient_account_id)
            OR m.status<>'outbound' OR m.return_plan<>'{}'::jsonb OR m.recall_requested_us IS NOT NULL
            OR s.closed_us IS NOT NULL OR NEW.issued_us<m.settled_us OR NEW.revision<>r
            OR (s.expires_us IS NOT NULL AND NEW.issued_us>=s.expires_us) THEN
            RAISE EXCEPTION 'Dismissal lacks active recipient-owned reinforcement'; END IF;
        RETURN NEW;
    END $$''')
    op.execute('CREATE TRIGGER validate_reinforcement_dismissal BEFORE INSERT OR UPDATE OR DELETE ON '
        'reinforcement_dismissals FOR EACH ROW EXECUTE FUNCTION validate_reinforcement_dismissal()')


def downgrade():
    # Refuse to erase actual history rather than silently translate dismissals.
    op.execute('''DO $$ BEGIN IF EXISTS(SELECT 1 FROM reinforcement_dismissals) THEN
        RAISE EXCEPTION 'Cannot downgrade existing reinforcement dismissal history'; END IF; END $$''')
    op.drop_table('reinforcement_dismissals')
    op.execute('DROP FUNCTION validate_reinforcement_dismissal()')
    op.drop_constraint('reinforcement_station_close', 'reinforcement_stations', type_='check')
    op.execute('''ALTER TABLE reinforcement_stations ADD CONSTRAINT reinforcement_station_close CHECK(
        (closed_us IS NULL AND outcome IS NULL) OR
        (closed_us IS NOT NULL AND outcome IS NOT NULL AND closed_us>=0
        AND outcome IN ('expired','blocked','recalled','lost')
        AND (arrived_us IS NULL OR closed_us BETWEEN arrived_us AND expires_us)))''')
