from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class EconomyCheckpoint(Base):
    __tablename__ = "economy_checkpoints"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "city_id"], ["cities.world_id", "cities.id"]),
        ForeignKeyConstraint(["world_id", "catalog_id"], ["worlds.id", "worlds.catalog_id"]),
        CheckConstraint("settled_us >= 0", name="economy_time"),
        Index("ix_economy_catchup", "world_id", "settled_us", "city_id"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID] = mapped_column(primary_key=True)
    catalog_id: Mapped[str] = mapped_column(String(64))
    settled_us: Mapped[int] = mapped_column(BigInteger)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class WorkforcePriority(Base):
    __tablename__ = "workforce_priorities"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "city_id"], ["cities.world_id", "cities.id"]),
        UniqueConstraint("world_id", "city_id", "priority", name="uq_workforce_priority",
                         deferrable=True, initially="DEFERRED"),
        CheckConstraint("priority BETWEEN 0 AND 5", name="workforce_priority_bounds"),
        CheckConstraint("sector IN ('heating','food','extraction','industry','civic','construction')",
                        name="workforce_sector"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID] = mapped_column(primary_key=True)
    sector: Mapped[str] = mapped_column(String(20), primary_key=True)
    priority: Mapped[int]
