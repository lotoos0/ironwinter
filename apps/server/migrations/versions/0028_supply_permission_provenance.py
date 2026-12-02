"""Immutable courier authorization provenance for an exact recipient and supplier."""
from alembic import op
import sqlalchemy as sa

revision = '0028'
down_revision = '0027'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint('uq_supply_permit_target', 'supply_permits',
        ['world_id', 'id', 'recipient_id', 'beneficiary_city_id'])
    op.add_column('supply_deliveries', sa.Column('permission_id', sa.Uuid(), nullable=True))
    op.create_foreign_key('fk_supply_permission_target', 'supply_deliveries', 'supply_permits',
        ['world_id', 'permission_id', 'recipient_id', 'city_id'],
        ['world_id', 'id', 'recipient_id', 'beneficiary_city_id'])
    op.create_check_constraint('supply_permission_required', 'supply_deliveries',
        '(city_id=recipient_city_id AND permission_id IS NULL) OR '
        '(city_id<>recipient_city_id AND permission_id IS NOT NULL)')
    op.execute("""CREATE FUNCTION protect_supply_permission_provenance() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NEW.permission_id IS DISTINCT FROM OLD.permission_id
            THEN RAISE EXCEPTION 'Supply permission provenance is immutable'; END IF;
          RETURN NEW;
        END $$""")
    op.execute("""CREATE TRIGGER supply_permission_provenance_immutable BEFORE UPDATE ON supply_deliveries
        FOR EACH ROW EXECUTE FUNCTION protect_supply_permission_provenance()""")


def downgrade() -> None:
    raise RuntimeError('Forward-only migration; restore a verified backup instead')
