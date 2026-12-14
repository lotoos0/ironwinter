from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKeyConstraint, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Message(Base):
    __tablename__ = 'chat_messages'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'sender_id'], ['cities.world_id', 'cities.id']),
        ForeignKeyConstraint(['world_id', 'recipient_id'], ['cities.world_id', 'cities.id']),
        ForeignKeyConstraint(['world_id', 'alliance_id', 'roster_revision'],
            ['alliance_events.world_id', 'alliance_events.alliance_id', 'alliance_events.revision']),
        CheckConstraint("channel IN ('global','regional','alliance','private') AND length(body) BETWEEN 1 AND 500 "
            "AND (channel='regional')=(region IS NOT NULL) AND region BETWEEN 0 AND 63 "
            "AND (channel='alliance')=(alliance_id IS NOT NULL) AND (alliance_id IS NULL)=(roster_revision IS NULL) "
            "AND (channel='private')=(recipient_id IS NOT NULL) AND sender_id<>recipient_id"),
        Index('ix_chat_scope', 'world_id', 'channel', 'sent_at', 'id'),
        Index('ix_chat_region', 'world_id', 'region', 'sent_at', 'id'),
        Index('ix_chat_alliance', 'world_id', 'alliance_id', 'sent_at', 'id'),
        Index('ix_chat_sender', 'world_id', 'sender_id', 'sent_at', 'id'),
        Index('ix_chat_recipient', 'world_id', 'recipient_id', 'sent_at', 'id'),
        Index('ix_chat_expiry', 'sent_at'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    sender_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(12))
    region: Mapped[int | None]
    alliance_id: Mapped[UUID | None]
    roster_revision: Mapped[int | None] = mapped_column(BigInteger)
    recipient_id: Mapped[UUID | None]
    body: Mapped[str] = mapped_column(String(500))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    hidden: Mapped[bool] = mapped_column(default=False)


class ChatFilter(Base):
    __tablename__ = 'chat_filters'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'owner_id'], ['cities.world_id', 'cities.id']),
        ForeignKeyConstraint(['world_id', 'other_id'], ['cities.world_id', 'cities.id']),
        CheckConstraint("owner_id<>other_id AND mode IN ('mute','block')"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    other_id: Mapped[UUID] = mapped_column(primary_key=True)
    mode: Mapped[str] = mapped_column(String(8))


class ChatReport(Base):
    __tablename__ = 'chat_reports'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'reporter_id'], ['cities.world_id', 'cities.id']),
        ForeignKeyConstraint(['world_id', 'message_id'], ['chat_messages.world_id', 'chat_messages.id'],
                             ondelete='CASCADE'),
        CheckConstraint("category IN ('spam','abuse','other')"),
        Index('ix_chat_report_queue', 'world_id', 'resolved', 'created_at'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    message_id: Mapped[UUID] = mapped_column(primary_key=True)
    reporter_id: Mapped[UUID] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved: Mapped[bool] = mapped_column(default=False)


class ChatSilence(Base):
    __tablename__ = 'chat_silences'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'city_id'], ['cities.world_id', 'cities.id']),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID] = mapped_column(primary_key=True)
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
