"""alliance_treasury"""
from alembic import op
import sqlalchemy as sa


revision = '0054'
down_revision = '0053'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('treasury_ledger',
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('alliance_id', sa.Uuid(), nullable=False),
    sa.Column('revision', sa.BigInteger(), nullable=False),
    sa.Column('roster_revision', sa.BigInteger(), nullable=False),
    sa.Column('account_id', sa.Uuid(), nullable=False),
    sa.Column('actor_id', sa.Uuid(), nullable=False),
    sa.Column('city_id', sa.Uuid(), nullable=False),
    sa.Column('ledger_id', sa.Uuid(), nullable=False),
    sa.Column('game_us', sa.BigInteger(), nullable=False),
    sa.Column('delta', sa.BigInteger(), nullable=False),
    sa.Column('balance', sa.BigInteger(), nullable=False),
    sa.CheckConstraint('revision > 0 AND roster_revision > 0 AND game_us >= 0 AND delta <> 0 AND balance BETWEEN 0 AND 9007199254740991 AND (delta < 0 OR city_id = actor_id)'),
    sa.ForeignKeyConstraint(['ledger_id'], ['resource_ledger.id'], ),
    sa.ForeignKeyConstraint(['world_id', 'actor_id', 'account_id'], ['cities.world_id', 'cities.id', 'cities.account_id'], ),
    sa.ForeignKeyConstraint(['world_id', 'alliance_id'], ['alliances.world_id', 'alliances.id'], ),
    sa.ForeignKeyConstraint(['world_id', 'city_id'], ['cities.world_id', 'cities.id'], ),
    sa.PrimaryKeyConstraint('world_id', 'alliance_id', 'revision'),
    sa.UniqueConstraint('ledger_id', name='uq_treasury_city_entry')
    )
    op.execute("""CREATE FUNCTION verify_treasury_entry() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE prior treasury_ledger;
    BEGIN
        IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'Immutable treasury history'; END IF;
        PERFORM 1 FROM worlds WHERE id=NEW.world_id FOR UPDATE;
        IF NOT EXISTS (SELECT 1 FROM alliances a JOIN world_clocks c USING (world_id)
            JOIN alliance_members m ON m.world_id=a.world_id AND m.alliance_id=a.id
            WHERE a.world_id=NEW.world_id AND a.id=NEW.alliance_id AND NOT a.disbanded
              AND a.revision=NEW.roster_revision AND c.revision=NEW.revision
              AND m.city_id=NEW.city_id AND (NEW.delta>0 OR a.leader_id=NEW.actor_id)) THEN
            RAISE EXCEPTION 'Invalid treasury authority';
        END IF;
        SELECT * INTO prior FROM treasury_ledger WHERE world_id=NEW.world_id
            AND alliance_id=NEW.alliance_id ORDER BY revision DESC LIMIT 1;
        IF NEW.revision<=prior.revision OR NEW.game_us<prior.game_us
            OR NEW.balance<>COALESCE(prior.balance,0)+NEW.delta THEN
            RAISE EXCEPTION 'Invalid treasury balance';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM resource_ledger l WHERE l.id=NEW.ledger_id
            AND l.city_id=NEW.city_id AND l.world_id=NEW.world_id AND l.resource='credits'
            AND l.delta=-NEW.delta AND l.game_us=NEW.game_us
            AND l.reason=(CASE WHEN NEW.delta>0 THEN 'treasury_deposit' ELSE 'treasury_payout' END)) THEN
            RAISE EXCEPTION 'Missing matching city entry';
        END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER treasury_history BEFORE INSERT OR UPDATE OR DELETE
        ON treasury_ledger FOR EACH ROW EXECUTE FUNCTION verify_treasury_entry()""")
    op.execute("""CREATE FUNCTION protect_treasury_credit() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF EXISTS (SELECT 1 FROM treasury_ledger WHERE ledger_id=OLD.id) THEN
            RAISE EXCEPTION 'Immutable treasury credit';
        END IF;
        IF TG_OP='DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER treasury_credit BEFORE UPDATE OR DELETE ON resource_ledger
        FOR EACH ROW WHEN (OLD.reason IN ('treasury_deposit','treasury_payout'))
        EXECUTE FUNCTION protect_treasury_credit()""")
    op.execute("""CREATE FUNCTION prevent_funded_disband() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF (SELECT balance FROM treasury_ledger WHERE world_id=NEW.world_id
            AND alliance_id=NEW.id ORDER BY revision DESC LIMIT 1)>0 THEN
            RAISE EXCEPTION 'Alliance treasury is not empty';
        END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER funded_disband BEFORE UPDATE OF disbanded ON alliances
        FOR EACH ROW WHEN (NEW.disbanded) EXECUTE FUNCTION prevent_funded_disband()""")


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve treasury history')
