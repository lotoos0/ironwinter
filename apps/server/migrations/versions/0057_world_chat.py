"""world_chat"""
from alembic import op
import sqlalchemy as sa


revision = '0057'
down_revision = '0056'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('chat_filters',
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('owner_id', sa.Uuid(), nullable=False),
    sa.Column('other_id', sa.Uuid(), nullable=False),
    sa.Column('mode', sa.String(length=8), nullable=False),
    sa.CheckConstraint("owner_id<>other_id AND mode IN ('mute','block')"),
    sa.ForeignKeyConstraint(['world_id', 'other_id'], ['cities.world_id', 'cities.id'], ),
    sa.ForeignKeyConstraint(['world_id', 'owner_id'], ['cities.world_id', 'cities.id'], ),
    sa.PrimaryKeyConstraint('world_id', 'owner_id', 'other_id')
    )
    op.create_table('chat_silences',
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('city_id', sa.Uuid(), nullable=False),
    sa.Column('until', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['world_id', 'city_id'], ['cities.world_id', 'cities.id'], ),
    sa.PrimaryKeyConstraint('world_id', 'city_id')
    )
    op.create_table('chat_messages',
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('sender_id', sa.Uuid(), nullable=False),
    sa.Column('channel', sa.String(length=12), nullable=False),
    sa.Column('region', sa.Integer(), nullable=True),
    sa.Column('alliance_id', sa.Uuid(), nullable=True),
    sa.Column('roster_revision', sa.BigInteger(), nullable=True),
    sa.Column('recipient_id', sa.Uuid(), nullable=True),
    sa.Column('body', sa.String(length=500), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('hidden', sa.Boolean(), nullable=False),
    sa.CheckConstraint("channel IN ('global','regional','alliance','private') AND length(body) BETWEEN 1 AND 500 AND (channel='regional')=(region IS NOT NULL) AND region BETWEEN 0 AND 63 AND (channel='alliance')=(alliance_id IS NOT NULL) AND (alliance_id IS NULL)=(roster_revision IS NULL) AND (channel='private')=(recipient_id IS NOT NULL) AND sender_id<>recipient_id"),
    sa.ForeignKeyConstraint(['world_id', 'alliance_id', 'roster_revision'], ['alliance_events.world_id', 'alliance_events.alliance_id', 'alliance_events.revision'], ),
    sa.ForeignKeyConstraint(['world_id', 'recipient_id'], ['cities.world_id', 'cities.id'], ),
    sa.ForeignKeyConstraint(['world_id', 'sender_id'], ['cities.world_id', 'cities.id'], ),
    sa.PrimaryKeyConstraint('world_id', 'id')
    )
    op.create_index('ix_chat_alliance', 'chat_messages', ['world_id', 'alliance_id', 'sent_at', 'id'], unique=False)
    op.create_index('ix_chat_expiry', 'chat_messages', ['sent_at'], unique=False)
    op.create_index('ix_chat_recipient', 'chat_messages', ['world_id', 'recipient_id', 'sent_at', 'id'], unique=False)
    op.create_index('ix_chat_region', 'chat_messages', ['world_id', 'region', 'sent_at', 'id'], unique=False)
    op.create_index('ix_chat_scope', 'chat_messages', ['world_id', 'channel', 'sent_at', 'id'], unique=False)
    op.create_index('ix_chat_sender', 'chat_messages', ['world_id', 'sender_id', 'sent_at', 'id'], unique=False)
    op.create_table('chat_reports',
    sa.Column('world_id', sa.Uuid(), nullable=False),
    sa.Column('message_id', sa.Uuid(), nullable=False),
    sa.Column('reporter_id', sa.Uuid(), nullable=False),
    sa.Column('category', sa.String(length=8), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('resolved', sa.Boolean(), nullable=False),
    sa.CheckConstraint("category IN ('spam','abuse','other')"),
    sa.ForeignKeyConstraint(['world_id', 'message_id'], ['chat_messages.world_id', 'chat_messages.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['world_id', 'reporter_id'], ['cities.world_id', 'cities.id'], ),
    sa.PrimaryKeyConstraint('world_id', 'message_id', 'reporter_id')
    )
    op.create_index('ix_chat_report_queue', 'chat_reports', ['world_id', 'resolved', 'created_at'], unique=False)


def downgrade() -> None:
    raise RuntimeError('Restore a verified backup to preserve chat reports')
