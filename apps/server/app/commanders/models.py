"""World-scoped commander ownership, unique assignments and conserved equipment."""
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.commanders import custody_models  # noqa: F401

_ATTRS = ("warfare", "engineering", "logistics", "leadership", "survival", "intelligence")
_ARRAY = "ARRAY[" + ",".join(f"'{a}'" for a in _ATTRS) + "]"
_ATTRIBUTE_CHECK = (
    f"jsonb_typeof(base_attributes) = 'object' AND base_attributes ?& {_ARRAY} "
    f"AND base_attributes - {_ARRAY} = '{{}}'::jsonb AND "
    + " AND ".join(f"(jsonb_typeof(base_attributes->'{a}') = 'number' "
        f"AND (base_attributes->>'{a}')::numeric BETWEEN 1 AND 100 "
        f"AND mod((base_attributes->>'{a}')::numeric, 1) = 0)" for a in _ATTRS)
)


class Commander(Base):
    __tablename__ = "commanders"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "city_id", "account_id"],
            ["cities.world_id", "cities.id", "cities.account_id"]),
        ForeignKeyConstraint(["world_id", "catalog_id"], ["worlds.id", "worlds.catalog_id"]),
        ForeignKeyConstraint(["world_id", "army_id", "city_id", "account_id"],
            ["armies.world_id", "armies.id", "armies.city_id", "armies.account_id"]),
        UniqueConstraint("world_id", "id"),
        UniqueConstraint('world_id', 'id', 'city_id', 'account_id', name='uq_commander_owner'),
        CheckConstraint("rarity IN ('common','uncommon','rare','epic','legendary','mythic')", name="commander_rarity"),
        CheckConstraint("experience BETWEEN 0 AND 240100 AND recruited_us >= 0", name="commander_progress"),
        CheckConstraint(_ATTRIBUTE_CHECK, name="commander_attributes"),
        CheckConstraint("jsonb_typeof(skills) = 'object' AND jsonb_typeof(equipment) = 'object'", name="commander_json_objects"),
        CheckConstraint("condition IN ('ready','wounded','captured') AND unavailable_until_us >= 0 "
            "AND ((condition = 'ready' AND unavailable_until_us = 0) OR "
            "(condition <> 'ready' AND unavailable_until_us > 0 AND role IS NULL))", name="commander_recovery"),
        CheckConstraint("(role IS NULL AND army_id IS NULL) OR "
            "(role IS NOT NULL AND role = 'army' AND army_id IS NOT NULL) OR "
            "(role IS NOT NULL AND role IN ('industry','research') AND army_id IS NULL)", name="commander_assignment"),
        Index("ix_commanders_owner", "world_id", "city_id", "id"),
        Index("ix_commanders_army", "world_id", "army_id", unique=True,
              postgresql_where=text("army_id IS NOT NULL")),
        Index("ix_commanders_civic", "world_id", "city_id", "role", unique=True,
              postgresql_where=text("role IN ('industry','research')")),
        Index("ix_commanders_recovery", "world_id", "unavailable_until_us", "id",
              postgresql_where=text("condition <> 'ready'")),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    call_sign: Mapped[str] = mapped_column(String(40))
    rarity: Mapped[str] = mapped_column(String(16))
    base_attributes: Mapped[dict[str, int]] = mapped_column(JSONB)
    experience: Mapped[int] = mapped_column(default=0)
    skills: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict)
    equipment: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    role: Mapped[str | None] = mapped_column(String(16))
    army_id: Mapped[UUID | None]
    condition: Mapped[str] = mapped_column(String(16), default="ready")
    unavailable_until_us: Mapped[int] = mapped_column(BigInteger, default=0)
    recruited_us: Mapped[int] = mapped_column(BigInteger)


class EquipmentStock(Base):
    __tablename__ = "equipment_stocks"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "city_id", "account_id"],
            ["cities.world_id", "cities.id", "cities.account_id"]),
        CheckConstraint("count BETWEEN 0 AND 10000", name="equipment_stock_count"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID] = mapped_column(primary_key=True)
    item: Mapped[str] = mapped_column(String(40), primary_key=True)
    account_id: Mapped[UUID]
    count: Mapped[int]


class EquipmentLedger(Base):
    __tablename__ = "equipment_ledger"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "city_id", "item"],
            ["equipment_stocks.world_id", "equipment_stocks.city_id", "equipment_stocks.item"]),
        CheckConstraint("delta <> 0 AND game_us >= 0", name="equipment_ledger_bounds"),
        Index("ix_equipment_ledger_city", "world_id", "city_id", "game_us", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    world_id: Mapped[UUID]
    city_id: Mapped[UUID]
    item: Mapped[str] = mapped_column(String(40))
    delta: Mapped[int]
    reason: Mapped[str] = mapped_column(String(32))
    correlation_id: Mapped[UUID]
    game_us: Mapped[int] = mapped_column(BigInteger)


class CommanderReward(Base):
    __tablename__ = "commander_rewards"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "commander_id"], ["commanders.world_id", "commanders.id"]),
        CheckConstraint("experience BETWEEN 0 AND 1000 AND game_us >= 0", name="commander_reward_bounds"),
        Index("ix_commander_reward_source", "world_id", "commander_id", "source", "game_us"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    commander_id: Mapped[UUID] = mapped_column(primary_key=True)
    event_id: Mapped[UUID] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(80))
    game_us: Mapped[int] = mapped_column(BigInteger)
    experience: Mapped[int]
    details: Mapped[dict[str, Any]] = mapped_column(JSONB)
