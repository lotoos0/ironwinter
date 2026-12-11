"""Immutable owned convoy escort consent; no player escort action enabled."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0048'
down_revision = '0047'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('escort_permits',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('world_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('catalog_id', sa.String(64), nullable=False),
        sa.Column('convoy_mission_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('convoy_kind', sa.String(16), nullable=False),
        sa.Column('owner_city_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('owner_account_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('provider_city_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('provider_account_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('allowed', sa.Boolean(), nullable=False),
        sa.Column('issued_us', sa.BigInteger(), nullable=False),
        sa.Column('revision', sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        sa.ForeignKeyConstraint(['world_id', 'convoy_mission_id', 'owner_city_id', 'owner_account_id', 'convoy_kind'],
            ['missions.world_id', 'missions.id', 'missions.city_id', 'missions.account_id', 'missions.kind']),
        sa.ForeignKeyConstraint(['world_id', 'provider_city_id', 'provider_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        sa.UniqueConstraint('world_id', 'revision', name='uq_escort_permit_revision'),
        sa.UniqueConstraint('world_id', 'id', 'convoy_mission_id', 'provider_city_id', name='uq_escort_permit_scope'),
        sa.CheckConstraint("convoy_kind IN ('market_delivery','field_supply','outpost_found','outpost_supply',"
            "'outpost_collect','outpost_upgrade') AND issued_us>=0 AND revision>=0 AND "
            '(owner_city_id=provider_city_id)=(owner_account_id=provider_account_id)', name='escort_permit_scope'))
    op.create_index('ix_escort_permit_pair', 'escort_permits', ['world_id', 'convoy_mission_id', 'provider_city_id', 'revision'])
    op.create_index('ix_escort_permit_owner', 'escort_permits', ['world_id', 'owner_city_id', 'revision'])
    op.execute("""CREATE FUNCTION validate_escort_permit() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE policy jsonb; target missions; active integer;
    BEGIN
      IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Escort consent history is immutable'; END IF;
      PERFORM 1 FROM worlds WHERE id=NEW.world_id FOR UPDATE;
      SELECT data->'escort' INTO policy FROM catalog_versions WHERE id=NEW.catalog_id;
      IF policy IS NULL OR policy->>'algorithm' IS DISTINCT FROM 'escort-1' THEN
        RAISE EXCEPTION 'Escort policy is not active'; END IF;
      SELECT * INTO target FROM missions WHERE world_id=NEW.world_id AND id=NEW.convoy_mission_id;
      IF target.id IS NULL OR NEW.issued_us<target.started_us OR
          NEW.revision IS DISTINCT FROM (SELECT revision FROM world_clocks WHERE world_id=NEW.world_id) THEN
        RAISE EXCEPTION 'Escort consent skipped its owned world boundary'; END IF;
      IF NEW.allowed THEN
        IF target.status='completed' OR target.recall_requested_us IS NOT NULL THEN
          RAISE EXCEPTION 'Escort convoy is not active'; END IF;
        SELECT count(*) INTO active FROM (
          SELECT DISTINCT ON (convoy_mission_id,provider_city_id) convoy_mission_id,provider_city_id,allowed
          FROM escort_permits WHERE world_id=NEW.world_id AND owner_city_id=NEW.owner_city_id
          ORDER BY convoy_mission_id,provider_city_id,revision DESC
        ) p JOIN missions m ON m.world_id=NEW.world_id AND m.id=p.convoy_mission_id
        WHERE p.allowed AND m.status<>'completed' AND m.recall_requested_us IS NULL
          AND (p.convoy_mission_id,p.provider_city_id)<>(NEW.convoy_mission_id,NEW.provider_city_id);
        IF active>=(policy->>'maximum_active_grants')::integer THEN
          RAISE EXCEPTION 'Escort consent quota exceeded'; END IF;
      END IF;
      RETURN NEW;
    END $$""")
    op.execute('CREATE TRIGGER validate_escort_permit BEFORE INSERT OR UPDATE OR DELETE ON escort_permits '
        'FOR EACH ROW EXECUTE FUNCTION validate_escort_permit()')


def downgrade():
    op.drop_table('escort_permits')
    op.execute('DROP FUNCTION validate_escort_permit()')
