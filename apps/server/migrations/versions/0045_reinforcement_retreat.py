"""Preserve actual defensive withdrawal without forging an owner recall."""
from alembic import op

revision = '0045'
down_revision = '0044'
branch_labels = None
depends_on = None


def constraint(outcomes):
    op.drop_constraint('reinforcement_station_close', 'reinforcement_stations', type_='check')
    op.execute(f'''ALTER TABLE reinforcement_stations ADD CONSTRAINT reinforcement_station_close CHECK(
        (closed_us IS NULL AND outcome IS NULL) OR
        (closed_us IS NOT NULL AND outcome IS NOT NULL AND closed_us>=0
        AND outcome IN ({outcomes})
        AND (arrived_us IS NULL OR closed_us BETWEEN arrived_us AND expires_us)))''')


def upgrade():
    constraint("'expired','blocked','recalled','lost','dismissed','retreated'")


def downgrade():
    op.execute('''DO $$ BEGIN IF EXISTS(SELECT 1 FROM reinforcement_stations WHERE outcome='retreated') THEN
        RAISE EXCEPTION 'Cannot downgrade existing reinforcement retreat history'; END IF; END $$''')
    constraint("'expired','blocked','recalled','lost','dismissed'")
