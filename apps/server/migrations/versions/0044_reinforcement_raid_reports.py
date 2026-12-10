"""Shared v2 raid history and immutable actual-owner report provenance."""
from alembic import op

revision = '0044'
down_revision = '0043'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''CREATE TABLE reinforcement_raid_battles (
        world_id UUID NOT NULL, raid_id UUID NOT NULL REFERENCES npc_raids(id),
        catalog_id VARCHAR(64) NOT NULL, army_id UUID NOT NULL, city_id UUID NOT NULL, account_id UUID NOT NULL,
        settled_us BIGINT NOT NULL, world_revision BIGINT NOT NULL, phase_count INTEGER NOT NULL,
        snapshot JSONB NOT NULL, snapshot_hash VARCHAR(64) NOT NULL, result JSONB NOT NULL, result_hash VARCHAR(64) NOT NULL,
        PRIMARY KEY(world_id,raid_id), FOREIGN KEY(world_id,catalog_id) REFERENCES worlds(id,catalog_id),
        FOREIGN KEY(world_id,army_id,city_id,account_id) REFERENCES armies(world_id,id,city_id,account_id),
        CONSTRAINT uq_reinforcement_raid_revision UNIQUE(world_id,world_revision),
        CONSTRAINT reinforcement_raid_bounds CHECK(settled_us>=0 AND world_revision>=0 AND phase_count BETWEEN 0 AND 13
            AND jsonb_typeof(snapshot)='object' AND jsonb_typeof(result)='object'))''')
    op.execute('''CREATE TABLE reinforcement_raid_rounds (
        world_id UUID NOT NULL, raid_id UUID NOT NULL, sequence INTEGER NOT NULL, payload JSONB NOT NULL,
        PRIMARY KEY(world_id,raid_id,sequence), FOREIGN KEY(world_id,raid_id) REFERENCES reinforcement_raid_battles(world_id,raid_id),
        CONSTRAINT reinforcement_raid_round_sequence CHECK(sequence BETWEEN 0 AND 12))''')
    op.execute('''CREATE TABLE reinforcement_raid_participants (
        world_id UUID NOT NULL, battle_id UUID NOT NULL, raid_id UUID NOT NULL, army_id UUID NOT NULL,
        city_id UUID NOT NULL, account_id UUID NOT NULL, mission_id UUID, role VARCHAR(16) NOT NULL,
        PRIMARY KEY(world_id,battle_id), FOREIGN KEY(world_id,raid_id) REFERENCES reinforcement_raid_battles(world_id,raid_id),
        FOREIGN KEY(world_id,battle_id,city_id,account_id) REFERENCES battles(world_id,id,city_id,account_id),
        FOREIGN KEY(world_id,army_id,city_id,account_id) REFERENCES armies(world_id,id,city_id,account_id),
        FOREIGN KEY(world_id,mission_id) REFERENCES reinforcement_orders(world_id,mission_id),
        CONSTRAINT uq_reinforcement_raid_army UNIQUE(world_id,raid_id,army_id),
        CONSTRAINT reinforcement_raid_participant_role CHECK((role='garrison' AND mission_id IS NULL)
            OR (role='reinforcement' AND mission_id IS NOT NULL)))''')
    op.execute("CREATE UNIQUE INDEX ix_reinforcement_raid_host ON reinforcement_raid_participants(world_id,raid_id) WHERE role='garrison'")
    op.execute('''CREATE FUNCTION protect_reinforcement_raid_battle() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE r RECORD; a RECORD; revision BIGINT; content JSONB;
    BEGIN
        IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Reinforcement raid history is immutable'; END IF;
        PERFORM 1 FROM worlds WHERE id=NEW.world_id FOR UPDATE;
        SELECT * INTO r FROM npc_raids WHERE id=NEW.raid_id AND world_id=NEW.world_id;
        SELECT * INTO a FROM armies WHERE world_id=NEW.world_id AND id=NEW.army_id;
        SELECT c.revision INTO revision FROM world_clocks c WHERE c.world_id=NEW.world_id;
        SELECT data INTO content FROM catalog_versions WHERE id=NEW.catalog_id;
        IF r.id IS NULL OR r.phase<>'outbound' OR r.camp_id IS NULL OR r.plan_hash IS NULL OR r.battle_id IS NOT NULL
            OR jsonb_array_length(r.units)=0
            OR r.changed_us<>NEW.settled_us OR r.due_us<>NEW.settled_us
            OR (r.city_id,r.account_id) IS DISTINCT FROM (NEW.city_id,NEW.account_id)
            OR a.kind IS DISTINCT FROM 'garrison' OR a.city_id IS DISTINCT FROM r.city_id
            OR NEW.world_revision IS DISTINCT FROM revision+1
            OR content->'reinforcement'->>'algorithm' IS DISTINCT FROM 'reinforcement-1'
            OR NEW.snapshot->>'version' IS DISTINCT FROM '2'
            OR NEW.snapshot->>'algorithm' IS DISTINCT FROM 'coalition-combat-1'
            OR NEW.snapshot->>'catalog_id' IS DISTINCT FROM NEW.catalog_id
            OR NEW.snapshot->>'source_army_id' IS DISTINCT FROM NEW.army_id::text
            OR jsonb_array_length(NEW.snapshot->'attackers') IS DISTINCT FROM 1
            OR COALESCE(jsonb_array_length(NEW.snapshot->'defenders'),0)<2
            OR NEW.result->>'algorithm' IS DISTINCT FROM 'coalition-combat-1'
            OR NEW.snapshot->'attackers'->0->'side'->'stacks' IS DISTINCT FROM r.units THEN
            RAISE EXCEPTION 'Reinforcement raid requires actual outbound owned arrival'; END IF;
        RETURN NEW;
    END $$''')
    op.execute('CREATE TRIGGER protect_reinforcement_raid_battle BEFORE INSERT OR UPDATE OR DELETE ON reinforcement_raid_battles '
        'FOR EACH ROW EXECUTE FUNCTION protect_reinforcement_raid_battle()')
    op.execute('''CREATE FUNCTION protect_reinforcement_raid_round() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Reinforcement round history is immutable'; END IF;
        IF NOT EXISTS(SELECT 1 FROM reinforcement_raid_battles b WHERE b.world_id=NEW.world_id AND b.raid_id=NEW.raid_id
            AND NEW.sequence<b.phase_count) THEN RAISE EXCEPTION 'Reinforcement round lacks its actual encounter'; END IF;
        RETURN NEW;
    END $$''')
    op.execute('CREATE TRIGGER protect_reinforcement_raid_round BEFORE INSERT OR UPDATE OR DELETE ON reinforcement_raid_rounds '
        'FOR EACH ROW EXECUTE FUNCTION protect_reinforcement_raid_round()')
    op.execute('''CREATE FUNCTION protect_reinforcement_raid_participant() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE e RECORD; b RECORD; o RECORD; s RECORD; m RECORD; a RECORD; point JSONB;
    BEGIN
        IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Reinforcement report binding is immutable'; END IF;
        SELECT * INTO e FROM reinforcement_raid_battles WHERE world_id=NEW.world_id AND raid_id=NEW.raid_id;
        SELECT * INTO b FROM battles WHERE world_id=NEW.world_id AND id=NEW.battle_id;
        SELECT * INTO a FROM armies WHERE world_id=NEW.world_id AND id=NEW.army_id;
        IF e.raid_id IS NULL OR b.id IS NULL OR b.kind<>'raid' OR b.catalog_id<>e.catalog_id OR b.game_us<>e.settled_us
            OR (b.army_id,b.city_id,b.account_id) IS DISTINCT FROM (NEW.army_id,NEW.city_id,NEW.account_id)
            OR b.snapshot->>'version' IS DISTINCT FROM '2' OR b.snapshot->>'encounter_id' IS DISTINCT FROM NEW.raid_id::text
            OR b.snapshot->>'source_army_id' IS DISTINCT FROM NEW.army_id::text
            OR b.snapshot->>'source_side' IS DISTINCT FROM 'defender'
            OR b.snapshot->>'army_kind' IS DISTINCT FROM a.kind
            OR b.result->>'winner' IS DISTINCT FROM e.result->>'winner'
            OR b.result->>'reason' IS DISTINCT FROM e.result->>'reason' THEN
            RAISE EXCEPTION 'Reinforcement report lost actual ownership or encounter'; END IF;
        IF NEW.role='garrison' THEN
            IF NEW.army_id<>e.army_id OR NEW.city_id<>e.city_id OR NEW.account_id<>e.account_id OR a.kind<>'garrison' THEN
                RAISE EXCEPTION 'Reinforcement host report is not its garrison'; END IF;
        ELSE
            SELECT * INTO o FROM reinforcement_orders WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
            SELECT * INTO s FROM reinforcement_stations WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
            SELECT * INTO m FROM missions WHERE world_id=NEW.world_id AND id=NEW.mission_id;
            point=m.plan->'points'->m.step;
            IF o.mission_id IS NULL OR s.mission_id IS NULL OR m.id IS NULL
                OR (o.army_id,o.city_id,o.account_id,o.recipient_city_id,o.recipient_account_id) IS DISTINCT FROM
                    (NEW.army_id,NEW.city_id,NEW.account_id,e.city_id,e.account_id)
                OR s.arrived_us IS NULL OR s.arrived_us>e.settled_us OR s.expires_us<=e.settled_us OR s.closed_us IS NOT NULL
                OR a.kind<>'field' OR a.status<>'deployed' OR m.status<>'outbound' OR m.return_plan<>'{}'::jsonb
                OR m.recall_requested_us IS NOT NULL OR m.settled_us<>e.settled_us OR m.due_us<=e.settled_us
                OR m.step<>(m.plan->>'turn_index')::integer OR point IS NULL
                OR (point->>0)::integer<>o.x OR (point->>1)::integer<>o.y THEN
                RAISE EXCEPTION 'Reinforcement report is outside its owned actual station'; END IF;
        END IF;
        RETURN NEW;
    END $$''')
    op.execute('CREATE TRIGGER protect_reinforcement_raid_participant BEFORE INSERT OR UPDATE OR DELETE ON reinforcement_raid_participants '
        'FOR EACH ROW EXECUTE FUNCTION protect_reinforcement_raid_participant()')


def downgrade():
    op.execute('''DO $$ BEGIN IF EXISTS(SELECT 1 FROM reinforcement_raid_battles) THEN
        RAISE EXCEPTION 'Cannot erase reinforcement raid history'; END IF; END $$''')
    for table in ('reinforcement_raid_participants', 'reinforcement_raid_rounds', 'reinforcement_raid_battles'):
        op.drop_table(table)
    for name in ('protect_reinforcement_raid_participant', 'protect_reinforcement_raid_round', 'protect_reinforcement_raid_battle'):
        op.execute('DROP FUNCTION '+name+'()')
