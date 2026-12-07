from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Battle(Base):
    __tablename__ = "battles"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "army_id", "city_id", "account_id"],
                             ["armies.world_id", "armies.id", "armies.city_id", "armies.account_id"]),
        UniqueConstraint("world_id", "id"),
        UniqueConstraint('world_id', 'id', 'city_id', 'account_id', name='uq_battle_owner'),
        CheckConstraint("game_us >= 0 AND kind IN ('development','pve','raid','pvp')", name="battle_bounds"),
        Index("ix_battles_owner_time", "world_id", "account_id", "game_us", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    army_id: Mapped[UUID]
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64), ForeignKey("catalog_versions.id"))
    kind: Mapped[str] = mapped_column(String(24))
    game_us: Mapped[int] = mapped_column(BigInteger)
    request_hash: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    snapshot_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict[str, Any]] = mapped_column(JSONB)
    result_hash: Mapped[str] = mapped_column(String(64))
    effects: Mapped[dict[str, Any]] = mapped_column(JSONB)


class BattleRound(Base):
    __tablename__ = "battle_rounds"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "battle_id"], ["battles.world_id", "battles.id"]),
        CheckConstraint("sequence BETWEEN 0 AND 12", name="battle_round_sequence"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    battle_id: Mapped[UUID] = mapped_column(primary_key=True)
    sequence: Mapped[int] = mapped_column(primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
