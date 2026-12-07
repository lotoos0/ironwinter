"""Physical owned city attacks and frozen accepted hostile provenance."""
from alembic import op
import sqlalchemy as sa

revision = '0032'
down_revision = '0031'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint('mission_state', 'missions', type_='check')
    op.create_check_constraint('mission_state', 'missions',
        "kind IN ('scout','expedition','boss_claim','outpost_found','outpost_supply','outpost_collect','outpost_upgrade',"
        "'market_delivery','field_supply','city_attack') AND status IN ('outbound','returning','completed')")
    op.drop_constraint('battle_bounds', 'battles', type_='check')
    op.create_check_constraint('battle_bounds', 'battles', "game_us>=0 AND kind IN ('development','pve','raid','pvp')")
    op.drop_constraint('relation_state', 'relation_events', type_='check')
    op.create_check_constraint('relation_state', 'relation_events',
        "relation IN ('neutral','hostile','war','non_aggression','trade_agreement','allied') "
        "AND action IN ('propose','accept','reject','withdraw','terminate','declare_war','hostile_dispatch')")
    op.drop_constraint('relation_action', 'relation_events', type_='check')
    op.create_check_constraint('relation_action', 'relation_events',
        "((action='propose' AND proposal_id IS NOT NULL AND proposer_city_id=actor_city_id) "
        "OR (action<>'propose' AND proposal_id IS NULL)) AND (action<>'declare_war' OR relation='war') "
        "AND (action<>'hostile_dispatch' OR relation IN ('hostile','war'))")
    op.create_unique_constraint('uq_relation_event_actor', 'relation_events',
        ['world_id', 'id', 'actor_city_id', 'actor_account_id'])
    op.create_table('city_attacks',
        sa.Column('world_id', sa.Uuid(), nullable=False), sa.Column('mission_id', sa.Uuid(), nullable=False),
        sa.Column('city_id', sa.Uuid(), nullable=False), sa.Column('account_id', sa.Uuid(), nullable=False),
        sa.Column('target_city_id', sa.Uuid(), nullable=False), sa.Column('target_account_id', sa.Uuid(), nullable=False),
        sa.Column('catalog_id', sa.String(64), nullable=False),
        sa.Column('mission_kind', sa.String(24), nullable=False, server_default='city_attack'),
        sa.Column('relation_event_id', sa.Uuid(), nullable=False), sa.Column('issued_us', sa.BigInteger(), nullable=False),
        sa.Column('settled_us', sa.BigInteger(), nullable=True), sa.Column('outcome', sa.String(24), nullable=True),
        sa.Column('attacker_battle_id', sa.Uuid(), nullable=True), sa.Column('defender_battle_id', sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint('world_id', 'mission_id'),
        sa.ForeignKeyConstraint(['world_id', 'mission_id', 'city_id', 'account_id', 'mission_kind'],
            ['missions.world_id', 'missions.id', 'missions.city_id', 'missions.account_id', 'missions.kind']),
        sa.ForeignKeyConstraint(['world_id', 'target_city_id', 'target_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        sa.ForeignKeyConstraint(['world_id', 'relation_event_id', 'city_id', 'account_id'],
            ['relation_events.world_id', 'relation_events.id', 'relation_events.actor_city_id', 'relation_events.actor_account_id']),
        sa.ForeignKeyConstraint(['world_id', 'attacker_battle_id', 'city_id', 'account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        sa.ForeignKeyConstraint(['world_id', 'defender_battle_id', 'target_city_id', 'target_account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        sa.CheckConstraint("mission_kind='city_attack' AND city_id<>target_city_id AND account_id<>target_account_id AND issued_us>=0",
            name='city_attack_identity'),
        sa.CheckConstraint("(settled_us IS NULL AND outcome IS NULL AND attacker_battle_id IS NULL AND defender_battle_id IS NULL) OR "
            "(settled_us IS NOT NULL AND outcome IS NOT NULL AND settled_us>=issued_us AND "
            "((outcome='battle' AND attacker_battle_id IS NOT NULL AND defender_battle_id IS NOT NULL "
            "AND attacker_battle_id<>defender_battle_id) OR (outcome IN ('blocked','recalled','lost') "
            "AND attacker_battle_id IS NULL AND defender_battle_id IS NULL)))", name='city_attack_resolution'))
    op.create_index('ix_city_attack_owner', 'city_attacks', ['world_id', 'city_id', 'issued_us'])
    op.create_index('ix_city_attack_target', 'city_attacks', ['world_id', 'target_city_id', 'issued_us'])
    op.execute("""CREATE FUNCTION protect_city_attack() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='DELETE' THEN RAISE EXCEPTION 'City attack history is immutable'; END IF;
            IF OLD.settled_us IS NOT NULL THEN RAISE EXCEPTION 'City attack resolution is immutable'; END IF;
            IF ROW(OLD.world_id,OLD.mission_id,OLD.city_id,OLD.account_id,OLD.target_city_id,OLD.target_account_id,
                OLD.catalog_id,OLD.mission_kind,OLD.relation_event_id,OLD.issued_us) IS DISTINCT FROM
               ROW(NEW.world_id,NEW.mission_id,NEW.city_id,NEW.account_id,NEW.target_city_id,NEW.target_account_id,
                NEW.catalog_id,NEW.mission_kind,NEW.relation_event_id,NEW.issued_us)
            THEN RAISE EXCEPTION 'Accepted city attack is immutable'; END IF;
            RETURN NEW;
        END $$""")
    op.execute("""CREATE TRIGGER city_attack_immutable BEFORE UPDATE OR DELETE ON city_attacks
        FOR EACH ROW EXECUTE FUNCTION protect_city_attack()""")


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
