"""Owned coalition city encounters and compatible custody pair provenance."""
from alembic import op
import sqlalchemy as sa

revision = '0046'
down_revision = '0045'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''CREATE TABLE coalition_city_battles (
        world_id UUID NOT NULL, mission_id UUID NOT NULL, catalog_id VARCHAR(64) NOT NULL,
        army_id UUID NOT NULL, city_id UUID NOT NULL, account_id UUID NOT NULL,
        settled_us BIGINT NOT NULL, world_revision BIGINT NOT NULL, phase_count INTEGER NOT NULL,
        snapshot JSONB NOT NULL, snapshot_hash VARCHAR(64) NOT NULL, result JSONB NOT NULL, result_hash VARCHAR(64) NOT NULL,
        PRIMARY KEY(world_id,mission_id), FOREIGN KEY(world_id,mission_id) REFERENCES city_attacks(world_id,mission_id),
        FOREIGN KEY(world_id,catalog_id) REFERENCES worlds(id,catalog_id),
        FOREIGN KEY(world_id,army_id,city_id,account_id) REFERENCES armies(world_id,id,city_id,account_id),
        CONSTRAINT uq_coalition_city_revision UNIQUE(world_id,world_revision),
        CONSTRAINT coalition_city_bounds CHECK(settled_us>=0 AND world_revision>=0 AND phase_count BETWEEN 0 AND 13
            AND jsonb_typeof(snapshot)='object' AND jsonb_typeof(result)='object'))''')
    op.execute('''CREATE TABLE coalition_city_rounds (
        world_id UUID NOT NULL, mission_id UUID NOT NULL, sequence INTEGER NOT NULL, payload JSONB NOT NULL,
        PRIMARY KEY(world_id,mission_id,sequence), FOREIGN KEY(world_id,mission_id) REFERENCES coalition_city_battles(world_id,mission_id),
        CONSTRAINT coalition_city_round_sequence CHECK(sequence BETWEEN 0 AND 12))''')
    op.execute('''CREATE TABLE coalition_city_participants (
        world_id UUID NOT NULL, battle_id UUID NOT NULL, mission_id UUID NOT NULL, army_id UUID NOT NULL,
        city_id UUID NOT NULL, account_id UUID NOT NULL, support_mission_id UUID, role VARCHAR(16) NOT NULL,
        PRIMARY KEY(world_id,battle_id), FOREIGN KEY(world_id,mission_id) REFERENCES coalition_city_battles(world_id,mission_id),
        FOREIGN KEY(world_id,battle_id,city_id,account_id) REFERENCES battles(world_id,id,city_id,account_id),
        FOREIGN KEY(world_id,army_id,city_id,account_id) REFERENCES armies(world_id,id,city_id,account_id),
        FOREIGN KEY(world_id,support_mission_id) REFERENCES reinforcement_orders(world_id,mission_id),
        CONSTRAINT uq_coalition_city_army UNIQUE(world_id,mission_id,army_id),
        CONSTRAINT coalition_city_participant_role CHECK((role IN ('attacker','garrison') AND support_mission_id IS NULL)
            OR (role='reinforcement' AND support_mission_id IS NOT NULL)))''')
    for role, name in [('attacker', 'attacker'), ('garrison', 'host')]:
        op.execute(f"CREATE UNIQUE INDEX ix_coalition_city_{name} ON coalition_city_participants(world_id,mission_id) WHERE role='{role}'")
    op.execute('''CREATE TABLE coalition_city_pairs (
        world_id UUID NOT NULL, mission_id UUID NOT NULL, attacker_battle_id UUID NOT NULL, defender_battle_id UUID NOT NULL,
        PRIMARY KEY(world_id,mission_id,attacker_battle_id,defender_battle_id),
        FOREIGN KEY(world_id,mission_id) REFERENCES coalition_city_battles(world_id,mission_id),
        FOREIGN KEY(world_id,attacker_battle_id) REFERENCES coalition_city_participants(world_id,battle_id),
        FOREIGN KEY(world_id,defender_battle_id) REFERENCES coalition_city_participants(world_id,battle_id),
        CONSTRAINT coalition_city_pair_distinct CHECK(attacker_battle_id<>defender_battle_id))''')
    op.execute('''CREATE FUNCTION protect_coalition_city_battle() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE o RECORD; m RECORD; a RECORD; revision BIGINT; content JSONB; pos RECORD;
    BEGIN
        IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Coalition city history is immutable'; END IF;
        PERFORM 1 FROM worlds WHERE id=NEW.world_id FOR UPDATE;
        SELECT * INTO o FROM city_attacks WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
        SELECT * INTO m FROM missions WHERE world_id=NEW.world_id AND id=NEW.mission_id;
        SELECT * INTO a FROM armies WHERE world_id=NEW.world_id AND id=NEW.army_id;
        SELECT * INTO pos FROM city_positions WHERE world_id=NEW.world_id AND city_id=NEW.city_id;
        SELECT c.revision INTO revision FROM world_clocks c WHERE c.world_id=NEW.world_id;
        SELECT data INTO content FROM catalog_versions WHERE id=NEW.catalog_id;
        IF o.mission_id IS NULL OR o.settled_us IS NOT NULL OR m.id IS NULL OR a.id IS NULL OR pos.city_id IS NULL
            OR o.catalog_id<>NEW.catalog_id OR m.catalog_id<>NEW.catalog_id OR o.target_city_id<>NEW.city_id
            OR o.target_account_id<>NEW.account_id OR a.kind<>'garrison' OR a.city_id<>NEW.city_id
            OR m.kind<>'city_attack' OR m.status<>'outbound' OR m.return_plan<>'{}'::jsonb
            OR m.recall_requested_us IS NOT NULL OR m.battle_id IS NOT NULL
            OR m.settled_us<>NEW.settled_us OR m.step<>(m.plan->>'turn_index')::integer
            OR m.plan->'points'->m.step IS DISTINCT FROM jsonb_build_array(pos.x,pos.y)
            OR NEW.world_revision IS DISTINCT FROM revision+1
            OR content->'reinforcement'->>'algorithm' IS DISTINCT FROM 'reinforcement-1'
            OR content->'city_combat'->>'algorithm' IS DISTINCT FROM 'city-combat-1'
            OR NEW.snapshot->>'version' IS DISTINCT FROM '2'
            OR NEW.snapshot->>'algorithm' IS DISTINCT FROM 'coalition-combat-1'
            OR NEW.snapshot->>'catalog_id' IS DISTINCT FROM NEW.catalog_id
            OR NEW.snapshot->>'source_army_id' IS DISTINCT FROM NEW.army_id::text
            OR jsonb_array_length(NEW.snapshot->'attackers') IS DISTINCT FROM 1
            OR COALESCE(jsonb_array_length(NEW.snapshot->'defenders'),0)<2
            OR NEW.snapshot->'attackers'->0->>'army_id' IS DISTINCT FROM m.army_id::text
            OR NEW.snapshot->'attackers'->0->>'city_id' IS DISTINCT FROM m.city_id::text
            OR NEW.snapshot->'attackers'->0->>'account_id' IS DISTINCT FROM m.account_id::text
            OR NEW.result->>'algorithm' IS DISTINCT FROM 'coalition-combat-1' THEN
            RAISE EXCEPTION 'Coalition city requires actual owned unresolved arrival'; END IF;
        RETURN NEW;
    END $$''')
    op.execute('CREATE TRIGGER protect_coalition_city_battle BEFORE INSERT OR UPDATE OR DELETE ON coalition_city_battles '
        'FOR EACH ROW EXECUTE FUNCTION protect_coalition_city_battle()')
    op.execute('''CREATE FUNCTION protect_coalition_city_round() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Coalition city rounds are immutable'; END IF;
        IF NOT EXISTS(SELECT 1 FROM coalition_city_battles e WHERE e.world_id=NEW.world_id AND e.mission_id=NEW.mission_id
            AND NEW.sequence<e.phase_count) THEN RAISE EXCEPTION 'Coalition city round lost encounter'; END IF;
        RETURN NEW;
    END $$''')
    op.execute('CREATE TRIGGER protect_coalition_city_round BEFORE INSERT OR UPDATE OR DELETE ON coalition_city_rounds '
        'FOR EACH ROW EXECUTE FUNCTION protect_coalition_city_round()')
    op.execute('''CREATE FUNCTION protect_coalition_city_participant() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE e RECORD; o RECORD; b RECORD; a RECORD; m RECORD; s RECORD; r RECORD;
    BEGIN
        IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Coalition city participant is immutable'; END IF;
        SELECT * INTO e FROM coalition_city_battles WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
        SELECT * INTO o FROM city_attacks WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
        SELECT * INTO b FROM battles WHERE world_id=NEW.world_id AND id=NEW.battle_id;
        SELECT * INTO a FROM armies WHERE world_id=NEW.world_id AND id=NEW.army_id;
        IF e.mission_id IS NULL OR b.id IS NULL OR b.kind<>'pvp' OR b.catalog_id<>e.catalog_id OR b.game_us<>e.settled_us
            OR (b.army_id,b.city_id,b.account_id) IS DISTINCT FROM (NEW.army_id,NEW.city_id,NEW.account_id)
            OR b.snapshot->>'version' IS DISTINCT FROM '2' OR b.snapshot->>'encounter_id' IS DISTINCT FROM NEW.mission_id::text
            OR b.snapshot->>'source_army_id' IS DISTINCT FROM NEW.army_id::text
            OR b.snapshot->>'army_kind' IS DISTINCT FROM a.kind
            OR b.snapshot->>'source_side' IS DISTINCT FROM (CASE WHEN NEW.role='attacker' THEN 'attacker' ELSE 'defender' END)
            OR b.result->>'winner' IS DISTINCT FROM e.result->>'winner' OR b.result->>'reason' IS DISTINCT FROM e.result->>'reason' THEN
            RAISE EXCEPTION 'Coalition city report lost actual ownership or encounter'; END IF;
        IF NEW.role='attacker' THEN
            SELECT * INTO m FROM missions WHERE world_id=NEW.world_id AND id=NEW.mission_id;
            IF (m.army_id,m.city_id,m.account_id) IS DISTINCT FROM (NEW.army_id,NEW.city_id,NEW.account_id) OR a.kind<>'field' THEN
                RAISE EXCEPTION 'Coalition city attacker is not its actual mission army'; END IF;
        ELSIF NEW.role='garrison' THEN
            IF (NEW.army_id,NEW.city_id,NEW.account_id) IS DISTINCT FROM (e.army_id,e.city_id,e.account_id) OR a.kind<>'garrison' THEN
                RAISE EXCEPTION 'Coalition city host is not its actual garrison'; END IF;
        ELSE
            SELECT * INTO r FROM reinforcement_orders WHERE world_id=NEW.world_id AND mission_id=NEW.support_mission_id;
            SELECT * INTO s FROM reinforcement_stations WHERE world_id=NEW.world_id AND mission_id=NEW.support_mission_id;
            SELECT * INTO m FROM missions WHERE world_id=NEW.world_id AND id=NEW.support_mission_id;
            IF r.mission_id IS NULL OR s.mission_id IS NULL OR m.id IS NULL
                OR (r.army_id,r.city_id,r.account_id,r.recipient_city_id,r.recipient_account_id) IS DISTINCT FROM
                    (NEW.army_id,NEW.city_id,NEW.account_id,e.city_id,e.account_id)
                OR s.arrived_us IS NULL OR s.arrived_us>e.settled_us OR s.expires_us<=e.settled_us OR s.closed_us IS NOT NULL
                OR a.kind<>'field' OR a.status<>'deployed' OR m.status<>'outbound' OR m.return_plan<>'{}'::jsonb
                OR m.recall_requested_us IS NOT NULL OR m.settled_us<>e.settled_us OR m.due_us<=e.settled_us
                OR m.step<>(m.plan->>'turn_index')::integer
                OR m.plan->'points'->m.step IS DISTINCT FROM jsonb_build_array(r.x,r.y) THEN
                RAISE EXCEPTION 'Coalition city support is outside its actual owned station'; END IF;
        END IF;
        RETURN NEW;
    END $$''')
    op.execute('CREATE TRIGGER protect_coalition_city_participant BEFORE INSERT OR UPDATE OR DELETE ON coalition_city_participants '
        'FOR EACH ROW EXECUTE FUNCTION protect_coalition_city_participant()')
    op.execute('''CREATE FUNCTION protect_coalition_city_pair() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Coalition city pair is immutable'; END IF;
        IF NOT EXISTS(SELECT 1 FROM coalition_city_participants a JOIN coalition_city_participants d ON
            a.world_id=d.world_id AND a.mission_id=d.mission_id
            WHERE a.world_id=NEW.world_id AND a.mission_id=NEW.mission_id AND a.battle_id=NEW.attacker_battle_id
                AND d.battle_id=NEW.defender_battle_id AND a.role='attacker' AND d.role IN ('garrison','reinforcement')) THEN
            RAISE EXCEPTION 'Coalition custody pair requires actual opposing participants'; END IF;
        RETURN NEW;
    END $$''')
    op.execute('CREATE TRIGGER protect_coalition_city_pair BEFORE INSERT OR UPDATE OR DELETE ON coalition_city_pairs '
        'FOR EACH ROW EXECUTE FUNCTION protect_coalition_city_pair()')
    op.add_column('commander_captures', sa.Column('coalition_mission_id', sa.Uuid(), nullable=True))
    op.create_foreign_key('fk_capture_coalition_city', 'commander_captures', 'coalition_city_pairs',
        ['world_id', 'coalition_mission_id', 'attacker_battle_id', 'defender_battle_id'],
        ['world_id', 'mission_id', 'attacker_battle_id', 'defender_battle_id'])
    op.drop_constraint('capture_origin', 'commander_captures', type_='check')
    op.create_check_constraint('capture_origin', 'commander_captures',
        'num_nonnulls(mission_id,interception_mission_id,coalition_mission_id)=1')


def downgrade():
    op.execute('''DO $$ BEGIN IF EXISTS(SELECT 1 FROM coalition_city_battles) OR
        EXISTS(SELECT 1 FROM commander_captures WHERE coalition_mission_id IS NOT NULL) THEN
        RAISE EXCEPTION 'Cannot downgrade existing coalition city/custody history'; END IF; END $$''')
    op.drop_constraint('capture_origin', 'commander_captures', type_='check')
    op.create_check_constraint('capture_origin', 'commander_captures',
        '(mission_id IS NOT NULL AND interception_mission_id IS NULL) OR '
        '(mission_id IS NULL AND interception_mission_id IS NOT NULL)')
    op.drop_constraint('fk_capture_coalition_city', 'commander_captures', type_='foreignkey')
    op.drop_column('commander_captures', 'coalition_mission_id')
    for table, function in [('coalition_city_pairs', 'protect_coalition_city_pair'),
            ('coalition_city_participants', 'protect_coalition_city_participant'),
            ('coalition_city_rounds', 'protect_coalition_city_round'), ('coalition_city_battles', 'protect_coalition_city_battle')]:
        op.drop_table(table)
        op.execute('DROP FUNCTION '+function+'()')
