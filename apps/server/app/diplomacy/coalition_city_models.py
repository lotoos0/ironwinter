"""Immutable shared city-PvP coalition history and actual owned report pairs."""
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class CoalitionCityBattle(Base):
    __tablename__ = 'coalition_city_battles'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'mission_id'], ['city_attacks.world_id', 'city_attacks.mission_id']),
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'army_id', 'city_id', 'account_id'],
            ['armies.world_id', 'armies.id', 'armies.city_id', 'armies.account_id']),
        UniqueConstraint('world_id', 'world_revision', name='uq_coalition_city_revision'),
        CheckConstraint('settled_us>=0 AND world_revision>=0 AND phase_count BETWEEN 0 AND 13 '
            "AND jsonb_typeof(snapshot)='object' AND jsonb_typeof(result)='object'", name='coalition_city_bounds'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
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


class CoalitionCityRound(Base):
    __tablename__ = 'coalition_city_rounds'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'mission_id'], ['coalition_city_battles.world_id', 'coalition_city_battles.mission_id']),
        CheckConstraint('sequence BETWEEN 0 AND 12', name='coalition_city_round_sequence'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    sequence: Mapped[int] = mapped_column(primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class CoalitionCityParticipant(Base):
    __tablename__ = 'coalition_city_participants'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'mission_id'], ['coalition_city_battles.world_id', 'coalition_city_battles.mission_id']),
        ForeignKeyConstraint(['world_id', 'battle_id', 'city_id', 'account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        ForeignKeyConstraint(['world_id', 'army_id', 'city_id', 'account_id'],
            ['armies.world_id', 'armies.id', 'armies.city_id', 'armies.account_id']),
        ForeignKeyConstraint(['world_id', 'support_mission_id'], ['reinforcement_orders.world_id', 'reinforcement_orders.mission_id']),
        UniqueConstraint('world_id', 'mission_id', 'army_id', name='uq_coalition_city_army'),
        CheckConstraint("(role IN ('attacker','garrison') AND support_mission_id IS NULL) OR "
            "(role='reinforcement' AND support_mission_id IS NOT NULL)", name='coalition_city_participant_role'),
        Index('ix_coalition_city_attacker', 'world_id', 'mission_id', unique=True,
            postgresql_where=text("role='attacker'")),
        Index('ix_coalition_city_host', 'world_id', 'mission_id', unique=True,
            postgresql_where=text("role='garrison'")),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    battle_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID]
    army_id: Mapped[UUID]
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    support_mission_id: Mapped[UUID | None]
    role: Mapped[str] = mapped_column(String(16))


class CoalitionCityPair(Base):
    __tablename__ = 'coalition_city_pairs'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'mission_id'], ['coalition_city_battles.world_id', 'coalition_city_battles.mission_id']),
        ForeignKeyConstraint(['world_id', 'attacker_battle_id'], ['coalition_city_participants.world_id', 'coalition_city_participants.battle_id']),
        ForeignKeyConstraint(['world_id', 'defender_battle_id'], ['coalition_city_participants.world_id', 'coalition_city_participants.battle_id']),
        CheckConstraint('attacker_battle_id<>defender_battle_id', name='coalition_city_pair_distinct'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    attacker_battle_id: Mapped[UUID] = mapped_column(primary_key=True)
    defender_battle_id: Mapped[UUID] = mapped_column(primary_key=True)
