"""Full-owned immutable interception acceptance; no public action activation."""
from alembic import op

revision = '0035'
down_revision = '0034'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint('mission_state', 'missions', type_='check')
    op.create_check_constraint('mission_state', 'missions',
        "kind IN ('scout','expedition','boss_claim','outpost_found','outpost_supply','outpost_collect','outpost_upgrade',"
        "'market_delivery','field_supply','city_attack','intercept') AND status IN ('outbound','returning','completed')")
    op.create_unique_constraint('uq_mission_interception_scope', 'missions',
        ['world_id', 'id', 'city_id', 'account_id', 'army_id', 'catalog_id', 'kind', 'started_us', 'plan_hash'])
    op.create_unique_constraint('uq_relation_interception_scope', 'relation_events',
        ['world_id', 'id', 'first_city_id', 'second_city_id', 'actor_city_id', 'actor_account_id', 'catalog_id', 'issued_us', 'action'])
    op.execute('''CREATE TABLE interception_orders (
        world_id UUID NOT NULL, mission_id UUID NOT NULL, city_id UUID NOT NULL, account_id UUID NOT NULL,
        army_id UUID NOT NULL, catalog_id VARCHAR(64) NOT NULL, mission_kind VARCHAR(16) NOT NULL DEFAULT 'intercept',
        plan_hash VARCHAR(64) NOT NULL, target_mission_id UUID NOT NULL, target_city_id UUID NOT NULL,
        target_account_id UUID NOT NULL, target_army_id UUID NOT NULL, target_kind VARCHAR(16) NOT NULL,
        target_started_us BIGINT NOT NULL, target_plan_hash VARCHAR(64) NOT NULL, relation_event_id UUID NOT NULL,
        first_city_id UUID NOT NULL, second_city_id UUID NOT NULL,
        relation_action VARCHAR(24) NOT NULL DEFAULT 'hostile_dispatch', issued_us BIGINT NOT NULL,
        target_settled_us BIGINT NOT NULL, target_due_us BIGINT NOT NULL, target_step INTEGER NOT NULL,
        observed_x INTEGER NOT NULL, observed_y INTEGER NOT NULL, x INTEGER NOT NULL, y INTEGER NOT NULL,
        patrol_seconds INTEGER NOT NULL, PRIMARY KEY (world_id,mission_id),
        FOREIGN KEY (world_id,catalog_id) REFERENCES worlds(id,catalog_id),
        FOREIGN KEY (world_id,mission_id,city_id,account_id,army_id,catalog_id,mission_kind,issued_us,plan_hash)
            REFERENCES missions(world_id,id,city_id,account_id,army_id,catalog_id,kind,started_us,plan_hash),
        FOREIGN KEY (world_id,target_mission_id,target_city_id,target_account_id,target_army_id,catalog_id,
            target_kind,target_started_us,target_plan_hash)
            REFERENCES missions(world_id,id,city_id,account_id,army_id,catalog_id,kind,started_us,plan_hash),
        FOREIGN KEY (world_id,relation_event_id,first_city_id,second_city_id,city_id,account_id,catalog_id,issued_us,relation_action)
            REFERENCES relation_events(world_id,id,first_city_id,second_city_id,actor_city_id,actor_account_id,catalog_id,issued_us,action),
        CONSTRAINT uq_interception_dispatch_event UNIQUE(world_id,relation_event_id),
        CONSTRAINT interception_identity CHECK (mission_kind='intercept' AND relation_action='hostile_dispatch'
            AND mission_id<>target_mission_id AND city_id<>target_city_id AND account_id<>target_account_id
            AND army_id<>target_army_id AND first_city_id<second_city_id AND city_id IN (first_city_id,second_city_id)
            AND target_city_id IN (first_city_id,second_city_id)),
        CONSTRAINT interception_time CHECK (issued_us>=0 AND target_started_us>=0 AND target_started_us<=target_settled_us
            AND target_settled_us<=issued_us AND issued_us<target_due_us AND target_step>=0 AND patrol_seconds BETWEEN 0 AND 86400),
        CONSTRAINT interception_points CHECK (x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255
            AND observed_x BETWEEN 0 AND 255 AND observed_y BETWEEN 0 AND 255))''')
    op.create_index('ix_interception_owner', 'interception_orders', ['world_id', 'city_id', 'issued_us'])
    op.create_index('ix_interception_target', 'interception_orders', ['world_id', 'target_mission_id', 'issued_us'])
    op.create_index('ix_interception_point', 'interception_orders', ['world_id', 'x', 'y'])
    op.execute('''CREATE FUNCTION protect_interception_order() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE a missions%ROWTYPE; t missions%ROWTYPE; policy JSONB; observed JSONB; planned JSONB;
        BEGIN
            IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Accepted interception is immutable'; END IF;
            PERFORM 1 FROM worlds WHERE id=NEW.world_id FOR UPDATE;
            SELECT data->'interception' INTO policy FROM catalog_versions WHERE id=NEW.catalog_id;
            IF policy->>'algorithm' IS DISTINCT FROM 'interception-1'
                OR jsonb_typeof(policy->'maximum_patrol_seconds') IS DISTINCT FROM 'number'
                OR (policy->>'maximum_patrol_seconds')::INTEGER NOT BETWEEN 0 AND 86400
                OR NEW.patrol_seconds>(policy->>'maximum_patrol_seconds')::INTEGER
            THEN RAISE EXCEPTION 'Interception policy is unavailable or patrol exceeds its bound'; END IF;
            SELECT * INTO a FROM missions WHERE world_id=NEW.world_id AND id=NEW.mission_id;
            IF NOT FOUND THEN RAISE EXCEPTION 'Interception has no owned physical mission'; END IF;
            IF a.kind<>'intercept' OR a.status<>'outbound' OR a.step<>0 OR a.settled_us<>NEW.issued_us
                OR a.started_us<>NEW.issued_us OR a.return_plan<>'{}'::JSONB OR a.recall_requested_us IS NOT NULL
            THEN RAISE EXCEPTION 'Interception is not a new physical dispatch'; END IF;
            planned=(a.plan->'points')->((a.plan->>'turn_index')::INTEGER);
            IF planned IS NULL OR (planned->>0)::INTEGER<>NEW.x OR (planned->>1)::INTEGER<>NEW.y
            THEN RAISE EXCEPTION 'Interception point does not match the owned trip'; END IF;
            SELECT * INTO t FROM missions WHERE world_id=NEW.world_id AND id=NEW.target_mission_id;
            IF NOT FOUND THEN RAISE EXCEPTION 'Interception has no target mission'; END IF;
            IF t.status='completed' OR t.settled_us<>NEW.target_settled_us OR t.due_us<>NEW.target_due_us
                OR t.step<>NEW.target_step OR NOT (t.settled_us<=NEW.issued_us AND NEW.issued_us<t.due_us)
            THEN RAISE EXCEPTION 'Interception target observation is stale'; END IF;
            observed=COALESCE(NULLIF(t.return_plan,'{}'::JSONB),t.plan)->'points'->t.step;
            IF observed IS NULL OR (observed->>0)::INTEGER<>NEW.observed_x OR (observed->>1)::INTEGER<>NEW.observed_y
            THEN RAISE EXCEPTION 'Interception target point is not current'; END IF;
            IF NOT EXISTS (SELECT 1 FROM armies r WHERE r.world_id=NEW.world_id AND r.id=NEW.army_id
                AND r.status='deployed' AND EXISTS (SELECT 1 FROM unit_stacks u WHERE u.world_id=r.world_id AND u.army_id=r.id AND u.count>0))
                OR NOT EXISTS (SELECT 1 FROM armies r WHERE r.world_id=NEW.world_id AND r.id=NEW.target_army_id
                AND r.status='deployed' AND EXISTS (SELECT 1 FROM unit_stacks u WHERE u.world_id=r.world_id AND u.army_id=r.id AND u.count>0))
            THEN RAISE EXCEPTION 'Interception needs actual deployed formations'; END IF;
            RETURN NEW;
        END $$''')
    op.execute('''CREATE TRIGGER interception_order_immutable BEFORE INSERT OR UPDATE OR DELETE ON interception_orders
        FOR EACH ROW EXECUTE FUNCTION protect_interception_order()''')


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
