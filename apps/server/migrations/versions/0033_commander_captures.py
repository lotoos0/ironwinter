"""Immutable owned commander custody facts from actual resolved city encounters."""
from alembic import op

revision = '0033'
down_revision = '0032'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint('uq_commander_owner', 'commanders', ['world_id', 'id', 'city_id', 'account_id'])
    op.create_unique_constraint('uq_city_attack_battles', 'city_attacks',
        ['world_id', 'mission_id', 'attacker_battle_id', 'defender_battle_id'])
    op.execute('''CREATE TABLE commander_captures (
        world_id UUID NOT NULL, id UUID NOT NULL, catalog_id VARCHAR(64) NOT NULL,
        commander_id UUID NOT NULL, city_id UUID NOT NULL, account_id UUID NOT NULL,
        captor_city_id UUID NOT NULL, captor_account_id UUID NOT NULL, mission_id UUID NOT NULL,
        losing_battle_id UUID NOT NULL, winning_battle_id UUID NOT NULL,
        attacker_battle_id UUID NOT NULL, defender_battle_id UUID NOT NULL,
        captured_us BIGINT NOT NULL, release_due_us BIGINT NOT NULL, ransom_quantity BIGINT NOT NULL,
        level INTEGER NOT NULL, initial_units INTEGER NOT NULL, initial_hp_milli BIGINT NOT NULL,
        lost_manpower INTEGER NOT NULL, world_revision BIGINT NOT NULL,
        PRIMARY KEY(world_id,id),
        CONSTRAINT uq_capture_battle_commander UNIQUE(world_id,commander_id,losing_battle_id),
        FOREIGN KEY(world_id,catalog_id) REFERENCES worlds(id,catalog_id),
        FOREIGN KEY(world_id,commander_id,city_id,account_id) REFERENCES commanders(world_id,id,city_id,account_id),
        FOREIGN KEY(world_id,commander_id,losing_battle_id) REFERENCES commander_rewards(world_id,commander_id,event_id),
        FOREIGN KEY(world_id,losing_battle_id,city_id,account_id) REFERENCES battles(world_id,id,city_id,account_id),
        FOREIGN KEY(world_id,winning_battle_id,captor_city_id,captor_account_id) REFERENCES battles(world_id,id,city_id,account_id),
        FOREIGN KEY(world_id,mission_id,attacker_battle_id,defender_battle_id)
            REFERENCES city_attacks(world_id,mission_id,attacker_battle_id,defender_battle_id),
        CONSTRAINT capture_bounds CHECK(city_id<>captor_city_id AND account_id<>captor_account_id AND captured_us>=0 AND release_due_us>captured_us
            AND level BETWEEN 1 AND 50 AND ransom_quantity BETWEEN 1 AND 5000000000000 AND initial_units BETWEEN 1 AND 1000000
            AND initial_hp_milli>0 AND lost_manpower>0 AND world_revision>=0),
        CONSTRAINT capture_encounter CHECK(attacker_battle_id<>defender_battle_id AND
            ((losing_battle_id=attacker_battle_id AND winning_battle_id=defender_battle_id) OR
            (losing_battle_id=defender_battle_id AND winning_battle_id=attacker_battle_id)))
    )''')
    op.create_index('ix_capture_owner', 'commander_captures', ['world_id', 'city_id', 'captured_us'])
    op.create_index('ix_capture_captor', 'commander_captures', ['world_id', 'captor_city_id', 'captured_us'])
    op.execute('''CREATE FUNCTION protect_commander_capture() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Commander capture evidence is immutable'; END $$''')
    op.execute('''CREATE TRIGGER commander_capture_immutable BEFORE UPDATE OR DELETE ON commander_captures
        FOR EACH ROW EXECUTE FUNCTION protect_commander_capture()''')


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
