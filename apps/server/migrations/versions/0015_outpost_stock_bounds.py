"""Constrain remote JSON quantities without rewriting the executed 0014 draft."""
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    resources = ("coal", "oil", "ore", "steel", "fuel", "food", "components", "credits")
    resource_array = "ARRAY[" + ",".join(f"'{r}'" for r in resources) + "]"
    stocks_check = (f"stocks ?& {resource_array} AND stocks - {resource_array} = '{{}}'::jsonb AND "
        + " AND ".join(f"(jsonb_typeof(stocks->'{r}') = 'number' AND (stocks->>'{r}')::numeric >= 0 "
                      f"AND mod((stocks->>'{r}')::numeric, 1) = 0)" for r in resources))
    op.create_check_constraint("outpost_stocks", "outposts", stocks_check)


def downgrade() -> None:
    raise RuntimeError("Remote stock constraints require forward fixes")
