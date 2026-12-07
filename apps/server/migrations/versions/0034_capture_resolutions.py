"""Append-only early custody resolutions bound to exact parties/price/deadline."""
from alembic import op

revision = '0034'
down_revision = '0033'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint('uq_capture_resolution_scope', 'commander_captures',
        ['world_id', 'id', 'city_id', 'account_id', 'captor_city_id', 'captor_account_id',
         'captured_us', 'release_due_us', 'ransom_quantity'])
    op.execute('''CREATE TABLE commander_capture_resolutions (
        world_id UUID NOT NULL, capture_id UUID NOT NULL, city_id UUID NOT NULL, account_id UUID NOT NULL,
        captor_city_id UUID NOT NULL, captor_account_id UUID NOT NULL, captured_us BIGINT NOT NULL,
        release_due_us BIGINT NOT NULL, ransom_quantity BIGINT NOT NULL, actor_city_id UUID NOT NULL,
        actor_account_id UUID NOT NULL, command_id UUID NOT NULL, resolved_us BIGINT NOT NULL,
        world_revision BIGINT NOT NULL, reason VARCHAR(16) NOT NULL, paid_quantity BIGINT NOT NULL,
        PRIMARY KEY(world_id,capture_id),
        CONSTRAINT uq_capture_resolution_command UNIQUE(world_id,actor_account_id,command_id),
        FOREIGN KEY(world_id,capture_id,city_id,account_id,captor_city_id,captor_account_id,captured_us,release_due_us,ransom_quantity)
            REFERENCES commander_captures(world_id,id,city_id,account_id,captor_city_id,captor_account_id,captured_us,release_due_us,ransom_quantity),
        CONSTRAINT capture_resolution_bounds CHECK(captured_us<=resolved_us AND resolved_us<release_due_us AND world_revision>=0 AND
            ((reason='ransom' AND actor_city_id=city_id AND actor_account_id=account_id AND paid_quantity=ransom_quantity) OR
            (reason='released' AND actor_city_id=captor_city_id AND actor_account_id=captor_account_id AND paid_quantity=0)))
    )''')
    op.execute('''CREATE TRIGGER capture_resolution_immutable BEFORE UPDATE OR DELETE ON commander_capture_resolutions
        FOR EACH ROW EXECUTE FUNCTION protect_commander_capture()''')


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
