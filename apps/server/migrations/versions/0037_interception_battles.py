"""Actual owned field encounters and compatible commander custody provenance."""
from alembic import op
import sqlalchemy as sa

revision = '0037'
down_revision = '0036'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute('''CREATE TABLE interception_battles (
        world_id UUID NOT NULL, mission_id UUID NOT NULL, catalog_id VARCHAR(64) NOT NULL,
        city_id UUID NOT NULL, account_id UUID NOT NULL, target_city_id UUID NOT NULL, target_account_id UUID NOT NULL,
        settled_us BIGINT NOT NULL, world_revision BIGINT NOT NULL, attacker_battle_id UUID NOT NULL,
        defender_battle_id UUID NOT NULL, loot JSONB NOT NULL, PRIMARY KEY(world_id,mission_id),
        FOREIGN KEY(world_id,mission_id) REFERENCES interception_orders(world_id,mission_id),
        FOREIGN KEY(world_id,catalog_id) REFERENCES worlds(id,catalog_id),
        FOREIGN KEY(world_id,attacker_battle_id,city_id,account_id) REFERENCES battles(world_id,id,city_id,account_id),
        FOREIGN KEY(world_id,defender_battle_id,target_city_id,target_account_id) REFERENCES battles(world_id,id,city_id,account_id),
        CONSTRAINT uq_interception_battles UNIQUE(world_id,mission_id,attacker_battle_id,defender_battle_id),
        CONSTRAINT interception_battle_bounds CHECK(settled_us>=0 AND world_revision>=0 AND city_id<>target_city_id
            AND account_id<>target_account_id AND attacker_battle_id<>defender_battle_id AND jsonb_typeof(loot)='object'))''')
    op.execute('''CREATE FUNCTION protect_interception_battle() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE o interception_orders%ROWTYPE; p interception_patrols%ROWTYPE;
            m missions%ROWTYPE; t missions%ROWTYPE; a battles%ROWTYPE; d battles%ROWTYPE; point JSONB;
        BEGIN
            IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Interception encounter evidence is immutable'; END IF;
            PERFORM 1 FROM worlds WHERE id=NEW.world_id FOR UPDATE;
            SELECT * INTO o FROM interception_orders WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
            IF NOT FOUND OR ROW(NEW.catalog_id,NEW.city_id,NEW.account_id,NEW.target_city_id,NEW.target_account_id)
                IS DISTINCT FROM ROW(o.catalog_id,o.city_id,o.account_id,o.target_city_id,o.target_account_id)
            THEN RAISE EXCEPTION 'Interception encounter lost its actual owned order'; END IF;
            SELECT * INTO p FROM interception_patrols WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
            IF NOT FOUND OR p.closed_us IS NOT NULL OR p.arrived_us IS NULL OR NEW.settled_us<p.arrived_us
                OR NOT (NEW.settled_us<p.expires_us OR (p.arrived_us=p.expires_us AND NEW.settled_us=p.arrived_us))
            THEN RAISE EXCEPTION 'Interception encounter is outside its physical window'; END IF;
            SELECT * INTO m FROM missions WHERE world_id=NEW.world_id AND id=NEW.mission_id;
            SELECT * INTO t FROM missions WHERE world_id=NEW.world_id AND id=o.target_mission_id;
            point=COALESCE(NULLIF(t.return_plan,'{}'::JSONB),t.plan)->'points'->t.step;
            IF m.settled_us<>NEW.settled_us OR m.step<>(m.plan->>'turn_index')::INTEGER OR m.return_plan<>'{}'::JSONB
                OR t.status='completed' OR NOT (t.settled_us<=NEW.settled_us AND NEW.settled_us<t.due_us)
                OR point IS NULL OR (point->>0)::INTEGER<>o.x OR (point->>1)::INTEGER<>o.y
            THEN RAISE EXCEPTION 'Interception encounter is not physically co-located'; END IF;
            SELECT * INTO a FROM battles WHERE world_id=NEW.world_id AND id=NEW.attacker_battle_id;
            SELECT * INTO d FROM battles WHERE world_id=NEW.world_id AND id=NEW.defender_battle_id;
            IF a.kind IS DISTINCT FROM 'pvp' OR d.kind IS DISTINCT FROM 'pvp'
                OR a.army_id IS DISTINCT FROM o.army_id OR d.army_id IS DISTINCT FROM o.target_army_id
                OR a.catalog_id IS DISTINCT FROM o.catalog_id OR d.catalog_id IS DISTINCT FROM o.catalog_id
                OR a.game_us IS DISTINCT FROM NEW.settled_us OR d.game_us IS DISTINCT FROM NEW.settled_us
                OR a.snapshot->>'source_side' IS DISTINCT FROM 'attacker'
                OR d.snapshot->>'source_side' IS DISTINCT FROM 'defender'
                OR a.snapshot->>'army_kind' IS DISTINCT FROM 'field' OR d.snapshot->>'army_kind' IS DISTINCT FROM 'field'
                OR a.result IS DISTINCT FROM d.result
                OR (a.snapshot-'source_side'-'army_name'-'city_name') IS DISTINCT FROM
                    (d.snapshot-'source_side'-'army_name'-'city_name')
            THEN RAISE EXCEPTION 'Interception requires matching actual field reports'; END IF;
            RETURN NEW;
        END $$''')
    op.execute('''CREATE TRIGGER interception_battle_immutable BEFORE INSERT OR UPDATE OR DELETE ON interception_battles
        FOR EACH ROW EXECUTE FUNCTION protect_interception_battle()''')
    op.drop_constraint('patrol_resolution', 'interception_patrols', type_='check')
    op.create_check_constraint('patrol_resolution', 'interception_patrols',
        "(closed_us IS NULL AND outcome IS NULL) OR (closed_us IS NOT NULL AND outcome IS NOT NULL "
        "AND closed_us>=0 AND outcome IN ('missed','blocked','recalled','lost','battle','interrupted') "
        'AND (arrived_us IS NULL OR closed_us BETWEEN arrived_us AND expires_us) '
        "AND (outcome IN ('recalled','lost','interrupted') OR arrived_us IS NOT NULL))")
    op.execute('''CREATE FUNCTION validate_interception_battle_closure() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.outcome='battle' AND NOT EXISTS (SELECT 1 FROM interception_battles b
                WHERE b.world_id=NEW.world_id AND b.mission_id=NEW.mission_id AND b.settled_us=NEW.closed_us)
            THEN RAISE EXCEPTION 'Patrol battle closure has no actual encounter'; END IF;
            RETURN NEW;
        END $$''')
    op.execute('''CREATE TRIGGER interception_battle_closure BEFORE UPDATE ON interception_patrols
        FOR EACH ROW EXECUTE FUNCTION validate_interception_battle_closure()''')
    op.execute('ALTER TABLE commander_captures ALTER COLUMN mission_id DROP NOT NULL')
    op.add_column('commander_captures', sa.Column('interception_mission_id', sa.Uuid(), nullable=True))
    op.create_foreign_key('fk_capture_interception', 'commander_captures', 'interception_battles',
        ['world_id', 'interception_mission_id', 'attacker_battle_id', 'defender_battle_id'],
        ['world_id', 'mission_id', 'attacker_battle_id', 'defender_battle_id'])
    op.create_check_constraint('capture_origin', 'commander_captures',
        '(mission_id IS NOT NULL AND interception_mission_id IS NULL) OR '
        '(mission_id IS NULL AND interception_mission_id IS NOT NULL)')


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
