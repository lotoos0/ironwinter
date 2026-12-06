"""Immutable joining boundary; never reconstruct simulation time from wall time."""
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ProtectionAnchor(Base):
    __tablename__ = 'protection_anchors'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'city_id', 'account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        CheckConstraint('started_us>=0 AND beginner_until_us>started_us', name='protection_anchor_time'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    started_us: Mapped[int] = mapped_column(BigInteger)
    beginner_until_us: Mapped[int] = mapped_column(BigInteger)


class BattleRecovery(Base):
    __tablename__ = 'battle_recoveries'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'battle_id', 'city_id', 'account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        ForeignKeyConstraint(['world_id', 'city_id'], ['protection_anchors.world_id', 'protection_anchors.city_id']),
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        UniqueConstraint('world_id', 'world_revision', name='uq_recovery_world_revision'),
        CheckConstraint('issued_us>=0 AND until_us>issued_us AND world_revision>0', name='recovery_time'),
        CheckConstraint('initial_hp_milli>0 AND lost_hp_milli>0 AND lost_hp_milli<=initial_hp_milli AND lost_manpower>0',
            name='recovery_loss'),
        Index('ix_recovery_city_revision', 'world_id', 'city_id', 'world_revision'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    battle_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    world_revision: Mapped[int] = mapped_column(BigInteger)
    issued_us: Mapped[int] = mapped_column(BigInteger)
    until_us: Mapped[int] = mapped_column(BigInteger)
    initial_hp_milli: Mapped[int] = mapped_column(BigInteger)
    lost_hp_milli: Mapped[int] = mapped_column(BigInteger)
    lost_manpower: Mapped[int] = mapped_column(BigInteger)
