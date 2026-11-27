"""World-scoped remote stores; JSON budgets never duplicate authoritative columns."""

from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

_RESOURCES = ("coal", "oil", "ore", "steel", "fuel", "food", "components", "credits")
_ARRAY = "ARRAY[" + ",".join(f"'{r}'" for r in _RESOURCES) + "]"
STOCKS_CHECK = f"stocks ?& {_ARRAY} AND stocks - {_ARRAY} = '{{}}'::jsonb AND " + " AND ".join(
    f"(jsonb_typeof(stocks->'{r}') = 'number' AND (stocks->>'{r}')::numeric >= 0 "
    f"AND mod((stocks->>'{r}')::numeric, 1) = 0)"
    for r in _RESOURCES
)


class Outpost(Base):
    __tablename__ = "outposts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["world_id", "city_id", "account_id"],
            ["cities.world_id", "cities.id", "cities.account_id"],
        ),
        ForeignKeyConstraint(["world_id", "catalog_id"], ["worlds.id", "worlds.catalog_id"]),
        UniqueConstraint("world_id", "id"),
        UniqueConstraint("world_id", "x", "y"),
        CheckConstraint(
            "x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255 AND region BETWEEN 0 AND 63",
            name="outpost_coordinates",
        ),
        CheckConstraint(
            "level BETWEEN 1 AND 20 AND crew BETWEEN 1 AND 10", name="outpost_crew_level"
        ),
        CheckConstraint("created_us >= 0 AND settled_us >= created_us", name="outpost_time"),
        CheckConstraint(
            "kind IN ('mining','oil','military','logistics','research','thermal')",
            name="outpost_kind",
        ),
        CheckConstraint(
            "deposit IS NULL OR deposit IN ('coal','ore','oil','food')", name="outpost_deposit"
        ),
        CheckConstraint(STOCKS_CHECK, name="outpost_stocks"),
        Index("ix_outposts_owner", "world_id", "account_id", "id"),
        Index("ix_outposts_due", "world_id", "settled_us", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16))
    x: Mapped[int]
    y: Mapped[int]
    region: Mapped[int]
    deposit: Mapped[str | None] = mapped_column(String(16))
    level: Mapped[int]
    crew: Mapped[int]
    created_us: Mapped[int] = mapped_column(BigInteger)
    settled_us: Mapped[int] = mapped_column(BigInteger)
    stocks: Mapped[dict[str, int]] = mapped_column(JSONB)
    budget: Mapped[dict[str, Any]] = mapped_column(JSONB)


class OutpostLedger(Base):
    __tablename__ = "outpost_ledger"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "outpost_id"], ["outposts.world_id", "outposts.id"]),
        CheckConstraint("game_us >= 0", name="outpost_ledger_time"),
        CheckConstraint(
            "resource IN ('coal','oil','ore','steel','fuel','food','components','credits')",
            name="outpost_ledger_resource",
        ),
        Index("ix_outpost_ledger_time", "world_id", "outpost_id", "game_us", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    world_id: Mapped[UUID]
    outpost_id: Mapped[UUID]
    resource: Mapped[str] = mapped_column(String(16))
    delta: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(String(32))
    correlation_id: Mapped[UUID]
    game_us: Mapped[int] = mapped_column(BigInteger)
