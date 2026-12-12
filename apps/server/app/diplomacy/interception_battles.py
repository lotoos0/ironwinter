"""Immutable owned field encounter evidence, separate from city attack history."""
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class InterceptionBattle(Base):
    __tablename__ = 'interception_battles'
    __table_args__ = (
        Index('ix_interception_battle_target', 'world_id', 'target_city_id', 'settled_us'),
        ForeignKeyConstraint(['world_id', 'mission_id'],
            ['interception_orders.world_id', 'interception_orders.mission_id']),
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'attacker_battle_id', 'city_id', 'account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        ForeignKeyConstraint(['world_id', 'defender_battle_id', 'target_city_id', 'target_account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        UniqueConstraint('world_id', 'mission_id', 'attacker_battle_id', 'defender_battle_id', name='uq_interception_battles'),
        CheckConstraint('settled_us>=0 AND world_revision>=0 AND city_id<>target_city_id AND account_id<>target_account_id '
            "AND attacker_battle_id<>defender_battle_id AND jsonb_typeof(loot)='object'", name='interception_battle_bounds'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    catalog_id: Mapped[str] = mapped_column(String(64))
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    target_city_id: Mapped[UUID]
    target_account_id: Mapped[UUID]
    settled_us: Mapped[int] = mapped_column(BigInteger)
    world_revision: Mapped[int] = mapped_column(BigInteger)
    attacker_battle_id: Mapped[UUID]
    defender_battle_id: Mapped[UUID]
    loot: Mapped[dict[str, int]] = mapped_column(JSONB)

    @property
    def outcome(self) -> str:
        return 'battle'


class FieldEncounter(Base):
    __tablename__ = 'field_encounters'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'mission_id'],
                             ['interception_battles.world_id', 'interception_battles.mission_id']),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    snapshot_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict[str, Any]] = mapped_column(JSONB)
    result_hash: Mapped[str] = mapped_column(String(64))


class FieldParticipant(Base):
    __tablename__ = 'field_participants'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'mission_id'], ['field_encounters.world_id', 'field_encounters.mission_id']),
        ForeignKeyConstraint(['world_id', 'escort_id'], ['escort_orders.world_id', 'escort_orders.mission_id']),
        ForeignKeyConstraint(['world_id', 'battle_id'], ['battles.world_id', 'battles.id']),
        UniqueConstraint('world_id', 'mission_id', 'army_id', name='uq_field_participant_army'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    battle_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID]
    army_id: Mapped[UUID]
    escort_id: Mapped[UUID | None]


class FieldPair(Base):
    __tablename__ = 'field_pairs'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'mission_id'], ['field_encounters.world_id', 'field_encounters.mission_id']),
        ForeignKeyConstraint(['world_id', 'attacker_battle_id'], ['field_participants.world_id', 'field_participants.battle_id']),
        ForeignKeyConstraint(['world_id', 'defender_battle_id'], ['field_participants.world_id', 'field_participants.battle_id']),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    attacker_battle_id: Mapped[UUID] = mapped_column(primary_key=True)
    defender_battle_id: Mapped[UUID] = mapped_column(primary_key=True)
