"""Durable bounded reinforcement station windows; no defensive combat activation."""
from alembic import op

revision = '0042'
down_revision = '0041'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''CREATE TABLE reinforcement_stations (
        world_id UUID NOT NULL, mission_id UUID NOT NULL, arrived_us BIGINT, expires_us BIGINT,
        closed_us BIGINT, outcome VARCHAR(24), PRIMARY KEY(world_id,mission_id),
        FOREIGN KEY(world_id,mission_id) REFERENCES reinforcement_orders(world_id,mission_id),
        CONSTRAINT reinforcement_station_window CHECK((arrived_us IS NULL AND expires_us IS NULL) OR
            (arrived_us IS NOT NULL AND expires_us IS NOT NULL AND arrived_us>=0 AND expires_us>=arrived_us)),
        CONSTRAINT reinforcement_station_close CHECK((closed_us IS NULL AND outcome IS NULL) OR
            (closed_us IS NOT NULL AND outcome IS NOT NULL AND closed_us>=0
            AND outcome IN ('expired','blocked','recalled','lost')
            AND (arrived_us IS NULL OR closed_us BETWEEN arrived_us AND expires_us))),
        CONSTRAINT reinforcement_station_expiry CHECK(outcome IS DISTINCT FROM 'expired' OR
            (expires_us IS NOT NULL AND closed_us=expires_us))
    )''')
    op.execute('''CREATE FUNCTION validate_reinforcement_station() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE m RECORD; o RECORD;
    BEGIN
        IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Reinforcement station cannot be deleted'; END IF;
        SELECT * INTO m FROM missions WHERE world_id=NEW.world_id AND id=NEW.mission_id;
        SELECT * INTO o FROM reinforcement_orders WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
        IF m.id IS NULL OR o.mission_id IS NULL OR m.kind<>'reinforce' THEN
            RAISE EXCEPTION 'Reinforcement station lacks its native order'; END IF;
        IF TG_OP='INSERT' THEN
            IF NEW.arrived_us IS NOT NULL OR NEW.expires_us IS NOT NULL OR NEW.closed_us IS NOT NULL
                OR NEW.outcome IS NOT NULL OR m.status<>'outbound' OR m.step<>0 OR m.return_plan<>'{}'::jsonb THEN
                RAISE EXCEPTION 'Reinforcement station must start pending'; END IF;
        ELSE
            IF (NEW.world_id,NEW.mission_id) IS DISTINCT FROM (OLD.world_id,OLD.mission_id)
                OR OLD.closed_us IS NOT NULL THEN RAISE EXCEPTION 'Closed reinforcement station is immutable'; END IF;
            IF OLD.arrived_us IS NOT NULL AND (NEW.arrived_us,NEW.expires_us) IS DISTINCT FROM
                (OLD.arrived_us,OLD.expires_us) THEN RAISE EXCEPTION 'Reinforcement window cannot change'; END IF;
            IF OLD.arrived_us IS NULL AND NEW.arrived_us IS NOT NULL THEN
                IF m.status<>'outbound' OR m.step<>(m.plan->>'turn_index')::integer
                    OR m.return_plan<>'{}'::jsonb OR NEW.arrived_us<>m.settled_us
                    OR NEW.expires_us<>NEW.arrived_us+o.station_seconds::bigint*1000000 THEN
                    RAISE EXCEPTION 'Reinforcement arrival is not its physical boundary'; END IF;
            END IF;
            IF NEW.closed_us IS NOT NULL AND NEW.closed_us<>m.settled_us THEN
                RAISE EXCEPTION 'Reinforcement closure is not its physical boundary'; END IF;
        END IF;
        RETURN NEW;
    END $$''')
    op.execute('CREATE TRIGGER validate_reinforcement_station BEFORE INSERT OR UPDATE OR DELETE ON reinforcement_stations '
        'FOR EACH ROW EXECUTE FUNCTION validate_reinforcement_station()')
    # Earlier source runtime refused every movement; do not invent arrivals.
    op.execute('INSERT INTO reinforcement_stations(world_id,mission_id) SELECT world_id,mission_id FROM reinforcement_orders')


def downgrade():
    op.drop_table('reinforcement_stations')
    op.execute('DROP FUNCTION validate_reinforcement_station()')
