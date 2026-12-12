"""Shared escorted interception snapshots and owned report bindings."""
from alembic import op

revision = '0050'
down_revision = '0049'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE field_encounters (
        world_id uuid NOT NULL, mission_id uuid NOT NULL, snapshot jsonb NOT NULL,
        snapshot_hash varchar(64) NOT NULL, result jsonb NOT NULL, result_hash varchar(64) NOT NULL,
        PRIMARY KEY(world_id,mission_id),
        FOREIGN KEY(world_id,mission_id) REFERENCES interception_battles(world_id,mission_id))""")
    op.execute("""CREATE TABLE field_participants (
        world_id uuid NOT NULL, battle_id uuid NOT NULL, mission_id uuid NOT NULL,
        army_id uuid NOT NULL, escort_id uuid, PRIMARY KEY(world_id,battle_id),
        CONSTRAINT uq_field_participant_army UNIQUE(world_id,mission_id,army_id),
        FOREIGN KEY(world_id,mission_id) REFERENCES field_encounters(world_id,mission_id),
        FOREIGN KEY(world_id,battle_id) REFERENCES battles(world_id,id),
        FOREIGN KEY(world_id,escort_id) REFERENCES escort_orders(world_id,mission_id))""")
    op.execute("""CREATE FUNCTION validate_field_history() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE receipt interception_battles%ROWTYPE; report battles%ROWTYPE; shared field_encounters%ROWTYPE;
    BEGIN
        IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'Immutable field history'; END IF;
        SELECT * INTO STRICT receipt FROM interception_battles
            WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
        IF TG_TABLE_NAME='field_encounters' THEN
            IF NOT EXISTS (SELECT 1 FROM battles b WHERE b.world_id=NEW.world_id
                AND b.id=receipt.defender_battle_id AND b.snapshot->>'encounter_kind'='field'
                AND b.snapshot->>'encounter_id'=NEW.mission_id::text
                AND b.snapshot->>'encounter_hash'=NEW.snapshot_hash
                AND NEW.snapshot->>'catalog_id'=receipt.catalog_id
                AND NEW.snapshot->>'source_army_id'=b.army_id::text
                AND jsonb_array_length(NEW.snapshot->'attackers')=1
                AND jsonb_array_length(NEW.snapshot->'defenders')>=2)
            THEN RAISE EXCEPTION 'Invalid field encounter'; END IF;
            RETURN NEW;
        END IF;
        SELECT * INTO STRICT shared FROM field_encounters WHERE world_id=NEW.world_id AND mission_id=NEW.mission_id;
        SELECT * INTO STRICT report FROM battles WHERE world_id=NEW.world_id AND id=NEW.battle_id;
        IF report.army_id<>NEW.army_id OR report.kind<>'pvp' OR report.game_us<>receipt.settled_us
            OR report.catalog_id<>receipt.catalog_id
            OR report.snapshot->>'encounter_id' IS DISTINCT FROM NEW.mission_id::text
            OR report.snapshot->>'encounter_hash' IS DISTINCT FROM shared.snapshot_hash
            OR report.snapshot->>'source_side' IS DISTINCT FROM
                (CASE WHEN report.id=receipt.attacker_battle_id THEN 'attacker' ELSE 'defender' END)
            OR NOT EXISTS (SELECT 1 FROM jsonb_array_elements(shared.snapshot ->
                (CASE WHEN report.id=receipt.attacker_battle_id THEN 'attackers' ELSE 'defenders' END)) f
                WHERE f->>'army_id'=report.army_id::text AND f->>'city_id'=report.city_id::text
                AND f->>'account_id'=report.account_id::text)
        THEN RAISE EXCEPTION 'Invalid field report owner'; END IF;
        IF report.id IN (receipt.attacker_battle_id,receipt.defender_battle_id) THEN
            IF NEW.escort_id IS NOT NULL THEN RAISE EXCEPTION 'Primary cannot be escort'; END IF;
        ELSIF NOT EXISTS (SELECT 1 FROM escort_orders e JOIN interception_orders i
            ON i.world_id=e.world_id AND i.target_mission_id=e.convoy_mission_id
            JOIN missions m ON m.world_id=e.world_id AND m.id=e.mission_id
            WHERE i.world_id=NEW.world_id AND i.mission_id=NEW.mission_id AND e.mission_id=NEW.escort_id
            AND e.army_id=report.army_id AND e.account_id=report.account_id AND e.city_id=report.city_id
            AND m.status<>'completed' AND m.recall_requested_us IS NULL AND m.return_plan='{}'::jsonb
            AND m.settled_us<=receipt.settled_us AND receipt.settled_us<m.due_us
            AND m.step BETWEEN (m.plan->>'turn_index')::int AND (m.plan->>'follow_end')::int
            AND m.plan->'points'->m.step=jsonb_build_array(i.x,i.y))
        THEN RAISE EXCEPTION 'Invalid physical escort participant'; END IF;
        RETURN NEW;
    END $$""")
    for table in ('field_encounters', 'field_participants'):
        op.execute('CREATE TRIGGER validate_field_history BEFORE INSERT OR UPDATE OR DELETE ON '
                   + table + ' FOR EACH ROW EXECUTE FUNCTION validate_field_history()')


def downgrade():
    raise RuntimeError('Restore a verified backup to preserve encounter history')
