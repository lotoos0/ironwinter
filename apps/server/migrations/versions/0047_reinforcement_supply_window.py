"""Bind stationary couriers to the actual immutable support window."""
from alembic import op
import sqlalchemy as sa

revision = '0047'
down_revision = '0046'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint('uq_reinforcement_supply_window', 'reinforcement_stations',
        ['world_id', 'mission_id', 'arrived_us', 'expires_us'])
    for name in ('reinforcement_arrived_us', 'reinforcement_expires_us'):
        op.add_column('supply_deliveries', sa.Column(name, sa.BigInteger(), nullable=True))
    op.create_foreign_key('fk_supply_reinforcement_window', 'supply_deliveries', 'reinforcement_stations',
        ['world_id', 'recipient_id', 'reinforcement_arrived_us', 'reinforcement_expires_us'],
        ['world_id', 'mission_id', 'arrived_us', 'expires_us'])
    op.drop_constraint('supply_recipient_phase', 'supply_deliveries', type_='check')
    op.create_check_constraint('supply_recipient_phase', 'supply_deliveries',
        "((recipient_phase='moving' AND patrol_arrived_us IS NULL AND patrol_expires_us IS NULL) OR "
        "(recipient_phase='patrol' AND recipient_kind='intercept' AND patrol_arrived_us IS NOT NULL "
        'AND patrol_expires_us IS NOT NULL AND 0<=patrol_arrived_us '
        'AND patrol_arrived_us<=meeting_us AND meeting_us<patrol_expires_us)) '
        'AND reinforcement_arrived_us IS NULL AND reinforcement_expires_us IS NULL OR '
        "(recipient_phase='reinforcement' AND recipient_kind='reinforce' "
        'AND patrol_arrived_us IS NULL AND patrol_expires_us IS NULL '
        'AND reinforcement_arrived_us IS NOT NULL AND reinforcement_expires_us IS NOT NULL '
        'AND 0<=reinforcement_arrived_us AND reinforcement_arrived_us<=meeting_us '
        'AND meeting_us<reinforcement_expires_us)')
    op.execute('''CREATE FUNCTION protect_reinforcement_supply_window() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE s reinforcement_stations%ROWTYPE; t missions%ROWTYPE; c missions%ROWTYPE; point JSONB;
        BEGIN
            IF TG_OP='UPDATE' AND ROW(OLD.reinforcement_arrived_us,OLD.reinforcement_expires_us)
                IS DISTINCT FROM ROW(NEW.reinforcement_arrived_us,NEW.reinforcement_expires_us)
            THEN RAISE EXCEPTION 'Courier reinforcement window is immutable'; END IF;
            IF TG_OP='INSERT' AND NEW.recipient_phase='reinforcement' THEN
                PERFORM 1 FROM worlds WHERE id=NEW.world_id FOR UPDATE;
                SELECT * INTO s FROM reinforcement_stations WHERE world_id=NEW.world_id AND mission_id=NEW.recipient_id;
                IF NOT FOUND OR s.closed_us IS NOT NULL OR s.arrived_us IS NULL
                    OR ROW(s.arrived_us,s.expires_us) IS DISTINCT FROM
                        ROW(NEW.reinforcement_arrived_us,NEW.reinforcement_expires_us)
                THEN RAISE EXCEPTION 'Courier reinforcement window is not active'; END IF;
                SELECT * INTO t FROM missions WHERE world_id=NEW.world_id AND id=NEW.recipient_id;
                SELECT * INTO c FROM missions WHERE world_id=NEW.world_id AND id=NEW.mission_id;
                point=(t.plan->'points')->t.step;
                IF t.kind<>'reinforce' OR t.status<>'outbound' OR t.return_plan<>'{}'::JSONB
                    OR t.recall_requested_us IS NOT NULL OR t.step<>(t.plan->>'turn_index')::INTEGER
                    OR t.step<>NEW.recipient_step OR t.settled_us>c.started_us
                    OR c.started_us<s.arrived_us OR c.started_us>=s.expires_us OR NEW.meeting_us<=c.started_us
                    OR NEW.recipient_plan_hash IS DISTINCT FROM t.plan_hash
                    OR point IS NULL OR (point->>0)::INTEGER<>NEW.x OR (point->>1)::INTEGER<>NEW.y
                THEN RAISE EXCEPTION 'Courier reinforcement rendezvous is not physical'; END IF;
            END IF;
            RETURN NEW;
        END $$''')
    op.execute('''CREATE TRIGGER reinforcement_supply_window BEFORE INSERT OR UPDATE ON supply_deliveries
        FOR EACH ROW EXECUTE FUNCTION protect_reinforcement_supply_window()''')


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
