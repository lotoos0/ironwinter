"""alliance_rosters"""
from alembic import op
import sqlalchemy as sa


revision = '0052'
down_revision = '0051'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('alliances',
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('catalog_id', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=48), nullable=False),
    sa.Column('name_key', sa.String(length=144), nullable=False),
    sa.Column('leader_id', sa.Uuid(), nullable=False),
    sa.Column('revision', sa.BigInteger(), nullable=False),
    sa.Column('disbanded', sa.Boolean(), nullable=False),
    sa.CheckConstraint('revision > 0 AND length(name) >= 3 AND length(name_key) >= 3'),
    sa.ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id'], ),
    sa.ForeignKeyConstraint(['world_id', 'leader_id'], ['cities.world_id', 'cities.id'], ),
    sa.PrimaryKeyConstraint('world_id', 'id'),
    sa.UniqueConstraint('world_id', 'name_key', name='uq_alliance_name')
    )
    op.create_table('alliance_events',
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('alliance_id', sa.Uuid(), nullable=False),
    sa.Column('revision', sa.BigInteger(), nullable=False),
    sa.Column('world_revision', sa.BigInteger(), nullable=False),
    sa.Column('issued_us', sa.BigInteger(), nullable=False),
    sa.Column('actor_id', sa.Uuid(), nullable=False),
    sa.Column('account_id', sa.Uuid(), nullable=False),
    sa.Column('action', sa.String(length=16), nullable=False),
    sa.Column('target_id', sa.Uuid(), nullable=True),
    sa.Column('invitation_id', sa.Uuid(), nullable=True),
    sa.CheckConstraint("(action IN ('invite','accept','decline','withdraw')) = (invitation_id IS NOT NULL)"),
    sa.CheckConstraint("(action IN ('invite','promote','demote','transfer','remove')) = (target_id IS NOT NULL)"),
    sa.CheckConstraint("(revision = 1) = (action = 'create')"),
    sa.CheckConstraint("action IN ('create','invite','accept','decline','withdraw','promote','demote','transfer','remove','leave','disband')"),
    sa.CheckConstraint('revision > 0 AND issued_us >= 0 AND world_revision > 0'),
    sa.ForeignKeyConstraint(['world_id', 'actor_id', 'account_id'], ['cities.world_id', 'cities.id', 'cities.account_id'], ),
    sa.ForeignKeyConstraint(['world_id', 'alliance_id'], ['alliances.world_id', 'alliances.id'], ),
    sa.ForeignKeyConstraint(['world_id', 'target_id'], ['cities.world_id', 'cities.id'], ),
    sa.PrimaryKeyConstraint('world_id', 'alliance_id', 'revision')
    )
    op.create_table('alliance_members',
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('city_id', sa.Uuid(), nullable=False),
    sa.Column('alliance_id', sa.Uuid(), nullable=False),
    sa.Column('officer', sa.Boolean(), nullable=False),
    sa.ForeignKeyConstraint(['world_id', 'alliance_id'], ['alliances.world_id', 'alliances.id'], ),
    sa.ForeignKeyConstraint(['world_id', 'city_id'], ['cities.world_id', 'cities.id'], ),
    sa.PrimaryKeyConstraint('world_id', 'city_id'),
    sa.UniqueConstraint('world_id', 'alliance_id', 'city_id', name='uq_alliance_member_scope')
    )
    op.create_table('alliance_invites',
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('alliance_id', sa.Uuid(), nullable=False),
    sa.Column('issuer_id', sa.Uuid(), nullable=False),
    sa.Column('recipient_id', sa.Uuid(), nullable=False),
    sa.CheckConstraint('issuer_id <> recipient_id'),
    sa.ForeignKeyConstraint(['world_id', 'alliance_id', 'issuer_id'], ['alliance_members.world_id', 'alliance_members.alliance_id', 'alliance_members.city_id'], ),
    sa.ForeignKeyConstraint(['world_id', 'recipient_id'], ['cities.world_id', 'cities.id'], ),
    sa.PrimaryKeyConstraint('world_id', 'id'),
    sa.UniqueConstraint('world_id', 'alliance_id', 'recipient_id', name='uq_alliance_invite')
    )
    op.create_index('ix_alliance_incoming', 'alliance_invites', ['world_id', 'recipient_id', 'id'], unique=False)
    op.execute("""CREATE FUNCTION guard_alliance_history() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'Alliance history is immutable'; END IF;
        IF NOT EXISTS (SELECT 1 FROM alliances a JOIN world_clocks c USING (world_id)
            JOIN catalog_versions v ON v.id=a.catalog_id
            WHERE a.world_id=NEW.world_id AND a.id=NEW.alliance_id
            AND a.revision=NEW.revision AND c.revision=NEW.world_revision
            AND v.data->'alliance'->>'algorithm'='alliance-1') OR
            (NEW.revision > 1 AND NOT EXISTS (SELECT 1 FROM alliance_events e
             WHERE e.world_id=NEW.world_id AND e.alliance_id=NEW.alliance_id
             AND e.revision=NEW.revision-1 AND e.issued_us<=NEW.issued_us
             AND e.world_revision<NEW.world_revision AND e.action<>'disband')) THEN
            RAISE EXCEPTION 'Invalid alliance revision';
        END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER alliance_history BEFORE INSERT OR UPDATE OR DELETE
        ON alliance_events FOR EACH ROW EXECUTE FUNCTION guard_alliance_history()""")
    op.execute("""CREATE FUNCTION check_alliance_roster() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE cap integer; current_row alliances; aid uuid; wid uuid;
    BEGIN
        IF TG_TABLE_NAME='alliances' THEN aid:=NEW.id; wid:=NEW.world_id;
        ELSIF TG_OP='DELETE' THEN aid:=OLD.alliance_id; wid:=OLD.world_id;
        ELSE aid:=NEW.alliance_id; wid:=NEW.world_id; END IF;
        IF TG_OP='UPDATE' AND TG_TABLE_NAME<>'alliances' THEN
            IF OLD.world_id<>wid OR OLD.alliance_id<>aid THEN
                RAISE EXCEPTION 'Cannot move a roster entry between alliances';
            END IF;
        END IF;
        SELECT * INTO STRICT current_row FROM alliances WHERE world_id=wid AND id=aid;
        SELECT (data->'alliance'->>'maximum_members')::integer INTO cap
            FROM catalog_versions WHERE id=current_row.catalog_id;
        IF cap IS NULL OR NOT EXISTS (SELECT 1 FROM alliance_events WHERE world_id=wid
            AND alliance_id=aid AND revision=current_row.revision
            AND (action='disband')=current_row.disbanded)
            OR (SELECT count(*) FROM alliance_members WHERE world_id=wid AND alliance_id=aid)
                > (CASE WHEN current_row.disbanded THEN 0 ELSE cap END)
            OR (NOT current_row.disbanded AND NOT EXISTS (SELECT 1 FROM alliance_members
                WHERE world_id=wid AND alliance_id=aid AND city_id=current_row.leader_id AND NOT officer))
            OR (SELECT count(*) FROM alliance_invites WHERE world_id=wid AND alliance_id=aid)>cap
            OR EXISTS (SELECT 1 FROM alliance_invites i JOIN alliance_members m
                ON m.world_id=i.world_id AND m.city_id=i.issuer_id
                WHERE i.world_id=wid AND i.alliance_id=aid AND NOT m.officer
                AND i.issuer_id<>current_row.leader_id) THEN
            RAISE EXCEPTION 'Invalid alliance roster';
        END IF;
        RETURN NULL;
    END $$""")
    for table in ('alliances', 'alliance_members', 'alliance_invites'):
        events = 'INSERT OR UPDATE' if table == 'alliances' else 'INSERT OR UPDATE OR DELETE'
        op.execute(f"""CREATE CONSTRAINT TRIGGER validate_{table} AFTER {events} ON {table}
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_alliance_roster()""")


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve alliance history')
