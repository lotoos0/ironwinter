"""Full-owned immutable reinforcement acceptance; runtime remains source gated."""
from alembic import op

revision = '0041'
down_revision = '0040'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint('mission_state', 'missions', type_='check')
    op.create_check_constraint('mission_state', 'missions',
        "kind IN ('scout','expedition','boss_claim','outpost_found','outpost_supply','outpost_collect','outpost_upgrade',"
        "'market_delivery','field_supply','city_attack','intercept','reinforce') AND status IN ('outbound','returning','completed')")
    op.execute('''CREATE TABLE reinforcement_orders (
        world_id UUID NOT NULL, mission_id UUID NOT NULL, city_id UUID NOT NULL, account_id UUID NOT NULL,
        army_id UUID NOT NULL, catalog_id VARCHAR(64) NOT NULL, mission_kind VARCHAR(16) NOT NULL DEFAULT 'reinforce',
        issued_us BIGINT NOT NULL, plan_hash VARCHAR(64) NOT NULL, permission_id UUID NOT NULL,
        recipient_city_id UUID NOT NULL, recipient_account_id UUID NOT NULL, x INTEGER NOT NULL, y INTEGER NOT NULL,
        station_seconds INTEGER NOT NULL, PRIMARY KEY(world_id,mission_id),
        CONSTRAINT reinforcement_order_bounds CHECK(mission_kind='reinforce' AND city_id<>recipient_city_id
            AND account_id<>recipient_account_id AND x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255
            AND station_seconds BETWEEN 0 AND 86400 AND issued_us>=0),
        FOREIGN KEY(world_id,mission_id,city_id,account_id,army_id,catalog_id,mission_kind,issued_us,plan_hash)
            REFERENCES missions(world_id,id,city_id,account_id,army_id,catalog_id,kind,started_us,plan_hash),
        FOREIGN KEY(world_id,permission_id,recipient_city_id,city_id)
            REFERENCES reinforcement_permits(world_id,id,recipient_city_id,provider_city_id),
        FOREIGN KEY(world_id,recipient_city_id,recipient_account_id) REFERENCES cities(world_id,id,account_id)
    )''')
    op.create_index('ix_reinforcement_order_recipient', 'reinforcement_orders', ['world_id', 'recipient_city_id', 'issued_us'])
    op.execute('''CREATE FUNCTION validate_reinforcement_order() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Reinforcement acceptance is immutable'; END IF;
        IF NOT EXISTS (
            SELECT 1 FROM missions m JOIN reinforcement_permits p ON p.world_id=m.world_id
              AND p.id=NEW.permission_id JOIN city_positions pos ON pos.world_id=m.world_id
              AND pos.city_id=NEW.recipient_city_id JOIN catalog_versions c ON c.id=m.catalog_id
            WHERE m.world_id=NEW.world_id AND m.id=NEW.mission_id AND m.kind='reinforce'
              AND m.status='outbound' AND m.step=0 AND m.started_us=m.settled_us
              AND p.allowed AND p.recipient_city_id=NEW.recipient_city_id AND p.provider_city_id=m.city_id
              AND p.id=(SELECT q.id FROM reinforcement_permits q WHERE q.world_id=p.world_id
                  AND q.recipient_city_id=p.recipient_city_id AND q.provider_city_id=p.provider_city_id
                  ORDER BY q.revision DESC LIMIT 1)
              AND p.issued_us<=m.started_us AND pos.x=NEW.x AND pos.y=NEW.y
              AND (m.plan->'points'->((m.plan->>'turn_index')::integer)->>0)::integer=NEW.x
              AND (m.plan->'points'->((m.plan->>'turn_index')::integer)->>1)::integer=NEW.y
              AND c.data->'reinforcement'->>'algorithm'='reinforcement-1'
              AND NEW.station_seconds<=COALESCE((c.data->'reinforcement'->>'maximum_station_seconds')::integer,86400)
        ) THEN RAISE EXCEPTION 'Reinforcement order does not match current native acceptance'; END IF;
        RETURN NEW;
    END $$''')
    op.execute('CREATE TRIGGER validate_reinforcement_order BEFORE INSERT OR UPDATE OR DELETE ON reinforcement_orders '
        'FOR EACH ROW EXECUTE FUNCTION validate_reinforcement_order()')


def downgrade():
    op.drop_table('reinforcement_orders')
    op.execute('DROP FUNCTION validate_reinforcement_order()')
    op.drop_constraint('mission_state', 'missions', type_='check')
    op.create_check_constraint('mission_state', 'missions',
        "kind IN ('scout','expedition','boss_claim','outpost_found','outpost_supply','outpost_collect','outpost_upgrade',"
        "'market_delivery','field_supply','city_attack','intercept') AND status IN ('outbound','returning','completed')")
