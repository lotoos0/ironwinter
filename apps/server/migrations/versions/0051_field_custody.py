"""Bind escorted captures to opposing reports from one actual interception."""
from alembic import op

revision = '0051'
down_revision = '0050'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE field_pairs (
        world_id uuid NOT NULL, mission_id uuid NOT NULL,
        attacker_battle_id uuid NOT NULL, defender_battle_id uuid NOT NULL,
        PRIMARY KEY(world_id,mission_id,attacker_battle_id,defender_battle_id),
        FOREIGN KEY(world_id,mission_id) REFERENCES field_encounters(world_id,mission_id),
        FOREIGN KEY(world_id,attacker_battle_id) REFERENCES field_participants(world_id,battle_id),
        FOREIGN KEY(world_id,defender_battle_id) REFERENCES field_participants(world_id,battle_id))""")
    op.execute("""CREATE FUNCTION validate_field_pair() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'Immutable field pair'; END IF;
        IF NOT EXISTS (SELECT 1 FROM interception_battles i
            JOIN field_participants a ON a.world_id=i.world_id AND a.mission_id=i.mission_id
                AND a.battle_id=i.attacker_battle_id
            JOIN field_participants d ON d.world_id=i.world_id AND d.mission_id=i.mission_id
                AND (d.battle_id=i.defender_battle_id OR d.escort_id IS NOT NULL)
            JOIN battles b ON b.world_id=d.world_id AND b.id=d.battle_id
            WHERE i.world_id=NEW.world_id AND i.mission_id=NEW.mission_id
                AND a.battle_id=NEW.attacker_battle_id AND d.battle_id=NEW.defender_battle_id
                AND b.account_id<>i.account_id AND b.city_id<>i.city_id)
        THEN RAISE EXCEPTION 'Missing opposing field reports'; END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER validate_field_pair BEFORE INSERT OR UPDATE OR DELETE ON field_pairs
        FOR EACH ROW EXECUTE FUNCTION validate_field_pair()""")
    op.execute("""ALTER TABLE commander_captures ADD COLUMN field_mission_id uuid,
        DROP CONSTRAINT capture_origin,
        ADD CONSTRAINT capture_origin CHECK
            (num_nonnulls(mission_id,interception_mission_id,coalition_mission_id,field_mission_id)=1),
        ADD CONSTRAINT fk_capture_field_pair FOREIGN KEY
            (world_id,field_mission_id,attacker_battle_id,defender_battle_id)
            REFERENCES field_pairs(world_id,mission_id,attacker_battle_id,defender_battle_id)""")


def downgrade():
    raise RuntimeError('Restore a verified backup to preserve custody history')
