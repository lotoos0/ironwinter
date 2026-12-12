"""Full-owned immutable escort acceptance; movement is not enabled."""
from alembic import op

revision = '0049'
down_revision = '0048'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint('mission_state', 'missions', type_='check')
    op.create_check_constraint('mission_state', 'missions',
        "kind IN ('scout','expedition','boss_claim','outpost_found','outpost_supply','outpost_collect','outpost_upgrade',"
        "'market_delivery','field_supply','city_attack','intercept','reinforce','escort') AND status IN ('outbound','returning','completed')")
    op.execute('''CREATE TABLE escort_orders (
      world_id UUID NOT NULL, mission_id UUID NOT NULL, city_id UUID NOT NULL, account_id UUID NOT NULL,
      army_id UUID NOT NULL, catalog_id VARCHAR(64) NOT NULL, mission_kind VARCHAR(16) NOT NULL DEFAULT 'escort',
      issued_us BIGINT NOT NULL, plan_hash VARCHAR(64) NOT NULL, permission_id UUID NOT NULL,
      convoy_mission_id UUID NOT NULL, convoy_city_id UUID NOT NULL, convoy_account_id UUID NOT NULL,
      convoy_army_id UUID NOT NULL, convoy_kind VARCHAR(16) NOT NULL, convoy_started_us BIGINT NOT NULL,
      convoy_plan_hash VARCHAR(64) NOT NULL, convoy_route_hash VARCHAR(64) NOT NULL,
      convoy_step INTEGER NOT NULL, convoy_settled_us BIGINT NOT NULL, convoy_due_us BIGINT NOT NULL,
      convoy_status VARCHAR(16) NOT NULL, x INTEGER NOT NULL, y INTEGER NOT NULL,
      PRIMARY KEY(world_id,mission_id),
      CONSTRAINT escort_order_bounds CHECK(mission_kind='escort' AND mission_id<>convoy_mission_id
        AND army_id<>convoy_army_id AND issued_us>=0 AND convoy_step>=0
        AND convoy_settled_us>=convoy_started_us AND convoy_due_us>convoy_settled_us
        AND convoy_status IN ('outbound','returning') AND x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255),
      FOREIGN KEY(world_id,mission_id,city_id,account_id,army_id,catalog_id,mission_kind,issued_us,plan_hash)
        REFERENCES missions(world_id,id,city_id,account_id,army_id,catalog_id,kind,started_us,plan_hash),
      FOREIGN KEY(world_id,permission_id,convoy_mission_id,city_id)
        REFERENCES escort_permits(world_id,id,convoy_mission_id,provider_city_id),
      FOREIGN KEY(world_id,convoy_mission_id,convoy_city_id,convoy_account_id,convoy_army_id,
          catalog_id,convoy_kind,convoy_started_us,convoy_plan_hash)
        REFERENCES missions(world_id,id,city_id,account_id,army_id,catalog_id,kind,started_us,plan_hash)
    )''')
    op.create_index('ix_escort_order_convoy', 'escort_orders', ['world_id', 'convoy_mission_id', 'issued_us'])
    op.execute('''CREATE FUNCTION validate_escort_order() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE cap integer;
    BEGIN
      IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Escort acceptance is immutable'; END IF;
      PERFORM 1 FROM worlds WHERE id=NEW.world_id FOR UPDATE;
      IF NOT EXISTS (
        SELECT 1 FROM missions own JOIN missions convoy ON convoy.world_id=own.world_id
          AND convoy.id=NEW.convoy_mission_id
        JOIN escort_permits p ON p.world_id=own.world_id AND p.id=NEW.permission_id
        JOIN catalog_versions c ON c.id=own.catalog_id
        JOIN armies a ON a.world_id=own.world_id AND a.id=own.army_id
        JOIN world_clocks clock ON clock.world_id=own.world_id
        WHERE own.world_id=NEW.world_id AND own.id=NEW.mission_id AND own.kind='escort'
          AND own.status='outbound' AND own.step=0 AND own.started_us=own.settled_us
          AND own.recall_requested_us IS NULL AND own.return_plan='{}'::jsonb AND a.status='deployed'
          AND NEW.issued_us>=clock.game_us
          AND p.allowed AND p.owner_city_id=convoy.city_id AND p.owner_account_id=convoy.account_id
          AND p.provider_city_id=own.city_id AND p.provider_account_id=own.account_id
          AND p.convoy_mission_id=convoy.id AND p.convoy_kind=convoy.kind AND p.catalog_id=c.id
          AND p.id=(SELECT q.id FROM escort_permits q WHERE q.world_id=p.world_id
              AND q.convoy_mission_id=p.convoy_mission_id AND q.provider_city_id=p.provider_city_id
              ORDER BY q.revision DESC LIMIT 1) AND p.issued_us<=NEW.issued_us
          AND convoy.status=NEW.convoy_status AND convoy.status<>'completed'
          AND convoy.recall_requested_us IS NULL AND convoy.step=NEW.convoy_step
          AND convoy.settled_us=NEW.convoy_settled_us AND convoy.due_us=NEW.convoy_due_us
          AND convoy.settled_us<=NEW.issued_us AND NEW.issued_us<convoy.due_us
          AND NEW.convoy_route_hash=CASE WHEN convoy.return_plan='{}'::jsonb
            THEN convoy.plan_hash ELSE convoy.return_plan_hash END
          AND (own.plan->'points'->((own.plan->>'turn_index')::integer)->>0)::integer=NEW.x
          AND (own.plan->'points'->((own.plan->>'turn_index')::integer)->>1)::integer=NEW.y
          AND c.data->'escort'->>'algorithm'='escort-1'
          AND COALESCE((SELECT relation FROM relation_events r WHERE r.world_id=own.world_id
            AND r.first_city_id=LEAST(own.city_id,convoy.city_id)
            AND r.second_city_id=GREATEST(own.city_id,convoy.city_id)
            ORDER BY pair_revision DESC LIMIT 1),'neutral') NOT IN ('hostile','war')
      ) THEN RAISE EXCEPTION 'Escort order does not match current native acceptance'; END IF;
      SELECT COALESCE((data->'escort'->>'maximum_active_orders')::integer,16) INTO cap
        FROM catalog_versions WHERE id=NEW.catalog_id;
      IF (SELECT count(*) FROM escort_orders e JOIN missions m ON m.world_id=e.world_id AND m.id=e.mission_id
          WHERE e.world_id=NEW.world_id AND e.city_id=NEW.city_id AND m.status<>'completed')>=cap THEN
        RAISE EXCEPTION 'Escort order quota exceeded'; END IF;
      RETURN NEW;
    END $$''')
    op.execute('CREATE TRIGGER validate_escort_order BEFORE INSERT OR UPDATE OR DELETE ON escort_orders '
        'FOR EACH ROW EXECUTE FUNCTION validate_escort_order()')


def downgrade():
    op.drop_table('escort_orders')
    op.execute('DROP FUNCTION validate_escort_order()')
    op.drop_constraint('mission_state', 'missions', type_='check')
    op.create_check_constraint('mission_state', 'missions',
        "kind IN ('scout','expedition','boss_claim','outpost_found','outpost_supply','outpost_collect','outpost_upgrade',"
        "'market_delivery','field_supply','city_attack','intercept','reinforce') AND status IN ('outbound','returning','completed')")
