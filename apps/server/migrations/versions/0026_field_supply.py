"""Physical field couriers with immutable meeting identity and once-only receipts."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0026'
down_revision = '0025'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint('mission_state', 'missions', type_='check')
    op.create_check_constraint('mission_state', 'missions',
        "kind IN ('scout','expedition','boss_claim','outpost_found','outpost_supply','outpost_collect',"
        "'outpost_upgrade','market_delivery','field_supply') AND status IN ('outbound','returning','completed')")
    op.create_table('supply_deliveries',
        sa.Column('mission_id', sa.Uuid(), nullable=False), sa.Column('world_id', sa.Uuid(), nullable=False),
        sa.Column('catalog_id', sa.String(64), nullable=False), sa.Column('city_id', sa.Uuid(), nullable=False),
        sa.Column('account_id', sa.Uuid(), nullable=False), sa.Column('courier_kind', sa.String(16), nullable=False),
        sa.Column('recipient_id', sa.Uuid(), nullable=False), sa.Column('recipient_city_id', sa.Uuid(), nullable=False),
        sa.Column('recipient_account_id', sa.Uuid(), nullable=False), sa.Column('recipient_kind', sa.String(16), nullable=False),
        sa.Column('recipient_step', sa.Integer(), nullable=False), sa.Column('recipient_plan_hash', sa.String(64), nullable=False),
        sa.Column('x', sa.Integer(), nullable=False), sa.Column('y', sa.Integer(), nullable=False),
        sa.Column('meeting_us', sa.BigInteger(), nullable=False), sa.Column('goods', postgresql.JSONB(), nullable=False),
        sa.Column('accepted', postgresql.JSONB(), nullable=False), sa.Column('outcome', sa.String(16), nullable=False),
        sa.Column('settled_us', sa.BigInteger(), nullable=True), sa.PrimaryKeyConstraint('mission_id'),
        sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        sa.ForeignKeyConstraint(['world_id', 'mission_id', 'city_id', 'account_id', 'courier_kind'],
            ['missions.world_id', 'missions.id', 'missions.city_id', 'missions.account_id', 'missions.kind']),
        sa.ForeignKeyConstraint(['world_id', 'recipient_id', 'recipient_city_id', 'recipient_account_id', 'recipient_kind'],
            ['missions.world_id', 'missions.id', 'missions.city_id', 'missions.account_id', 'missions.kind']),
        sa.CheckConstraint("courier_kind='field_supply' AND recipient_kind<>'field_supply' AND mission_id<>recipient_id",
            name='supply_distinct_missions'),
        sa.CheckConstraint('meeting_us>0 AND recipient_step>=0 AND x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255',
            name='supply_meeting'),
        sa.CheckConstraint("jsonb_typeof(goods)='object' AND jsonb_typeof(accepted)='object'", name='supply_quantities'),
        sa.CheckConstraint("(outcome='pending' AND settled_us IS NULL AND accepted='{}'::jsonb) OR "
            "(outcome IN ('delivered','full','missed','recalled','lost') AND settled_us IS NOT NULL AND settled_us>=0)",
            name='supply_lifecycle'))
    op.create_index('ix_supply_owner', 'supply_deliveries', ['world_id', 'account_id', 'meeting_us', 'mission_id'])
    op.create_index('ix_supply_recipient', 'supply_deliveries', ['world_id', 'recipient_id', 'meeting_us'])
    op.execute("""CREATE FUNCTION protect_supply_delivery() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN
        IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Field supply history is immutable'; END IF;
        IF OLD.settled_us IS NOT NULL OR ROW(NEW.mission_id,NEW.world_id,NEW.catalog_id,NEW.city_id,NEW.account_id,
          NEW.courier_kind,NEW.recipient_id,NEW.recipient_city_id,NEW.recipient_account_id,NEW.recipient_kind,
          NEW.recipient_step,NEW.recipient_plan_hash,NEW.x,NEW.y,NEW.meeting_us,NEW.goods)
          IS DISTINCT FROM ROW(OLD.mission_id,OLD.world_id,OLD.catalog_id,OLD.city_id,OLD.account_id,
          OLD.courier_kind,OLD.recipient_id,OLD.recipient_city_id,OLD.recipient_account_id,OLD.recipient_kind,
          OLD.recipient_step,OLD.recipient_plan_hash,OLD.x,OLD.y,OLD.meeting_us,OLD.goods)
        THEN RAISE EXCEPTION 'Field supply receipt or meeting identity is immutable'; END IF;
        RETURN NEW;
      END $$""")
    op.execute("""CREATE TRIGGER supply_delivery_immutable BEFORE UPDATE OR DELETE ON supply_deliveries
        FOR EACH ROW EXECUTE FUNCTION protect_supply_delivery()""")


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
