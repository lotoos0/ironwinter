"""Append-only shared NPC raid resolution and privately owned report bindings."""
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ReinforcementRaidBattle(Base):
    __tablename__ = 'reinforcement_raid_battles'
    __table_args__ = (
        ForeignKeyConstraint(['raid_id'], ['npc_raids.id']),
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'army_id', 'city_id', 'account_id'],
            ['armies.world_id', 'armies.id', 'armies.city_id', 'armies.account_id']),
        UniqueConstraint('world_id', 'world_revision', name='uq_reinforcement_raid_revision'),
        CheckConstraint('settled_us>=0 AND world_revision>=0 AND phase_count BETWEEN 0 AND 13 '
            "AND jsonb_typeof(snapshot)='object' AND jsonb_typeof(result)='object'",
            name='reinforcement_raid_bounds'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    raid_id: Mapped[UUID] = mapped_column(primary_key=True)
    catalog_id: Mapped[str] = mapped_column(String(64))
    army_id: Mapped[UUID]
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    settled_us: Mapped[int] = mapped_column(BigInteger)
    world_revision: Mapped[int] = mapped_column(BigInteger)
    phase_count: Mapped[int]
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    snapshot_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict[str, Any]] = mapped_column(JSONB)
    result_hash: Mapped[str] = mapped_column(String(64))


class ReinforcementRaidRound(Base):
    __tablename__ = 'reinforcement_raid_rounds'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'raid_id'], ['reinforcement_raid_battles.world_id', 'reinforcement_raid_battles.raid_id']),
        CheckConstraint('sequence BETWEEN 0 AND 12', name='reinforcement_raid_round_sequence'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    raid_id: Mapped[UUID] = mapped_column(primary_key=True)
    sequence: Mapped[int] = mapped_column(primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class ReinforcementRaidParticipant(Base):
    __tablename__ = 'reinforcement_raid_participants'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'raid_id'], ['reinforcement_raid_battles.world_id', 'reinforcement_raid_battles.raid_id']),
        ForeignKeyConstraint(['world_id', 'battle_id', 'city_id', 'account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        ForeignKeyConstraint(['world_id', 'army_id', 'city_id', 'account_id'],
            ['armies.world_id', 'armies.id', 'armies.city_id', 'armies.account_id']),
        ForeignKeyConstraint(['world_id', 'mission_id'], ['reinforcement_orders.world_id', 'reinforcement_orders.mission_id']),
        UniqueConstraint('world_id', 'raid_id', 'army_id', name='uq_reinforcement_raid_army'),
        CheckConstraint("(role='garrison' AND mission_id IS NULL) OR (role='reinforcement' AND mission_id IS NOT NULL)",
            name='reinforcement_raid_participant_role'),
        Index('ix_reinforcement_raid_host', 'world_id', 'raid_id', unique=True,
            postgresql_where=text("role='garrison'")),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    battle_id: Mapped[UUID] = mapped_column(primary_key=True)
    raid_id: Mapped[UUID]
    army_id: Mapped[UUID]
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    mission_id: Mapped[UUID | None]
    role: Mapped[str] = mapped_column(String(16))
