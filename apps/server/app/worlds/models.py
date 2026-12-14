from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class CatalogVersion(Base):
    __tablename__ = "catalog_versions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)


class World(Base):
    __tablename__ = "worlds"
    __table_args__ = (CheckConstraint("mode IN ('public','development')", name="world_mode"),
                      UniqueConstraint("id", "catalog_id", name="uq_world_catalog"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(12))
    owner_id: Mapped[UUID | None] = mapped_column(ForeignKey("accounts.id"))
    catalog_id: Mapped[str] = mapped_column(ForeignKey("catalog_versions.id"))
    seed: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WorldSeason(Base):
    __tablename__ = "world_seasons"
    __table_args__ = (
        CheckConstraint("start_us >= 0 AND days BETWEEN 90 AND 180", name="season_bounds"),
        UniqueConstraint("successor_id", name="uq_world_season_successor"),
    )
    world_id: Mapped[UUID] = mapped_column(ForeignKey("worlds.id"), primary_key=True)
    start_us: Mapped[int] = mapped_column(BigInteger)
    days: Mapped[int]
    successor_id: Mapped[UUID | None] = mapped_column(ForeignKey("world_seasons.world_id"))


class WorldClock(Base):
    __tablename__ = "world_clocks"
    __table_args__ = (
        CheckConstraint("speed IN (1,5,10)", name="clock_speed"),
        CheckConstraint("game_us >= 0 AND revision >= 0", name="clock_nonnegative"),
    )
    world_id: Mapped[UUID] = mapped_column(ForeignKey("worlds.id"), primary_key=True)
    game_us: Mapped[int] = mapped_column(BigInteger, default=0)
    wall_anchor: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    speed: Mapped[int] = mapped_column(default=1)
    paused: Mapped[bool] = mapped_column(default=False)
    revision: Mapped[int] = mapped_column(BigInteger, default=0)


class Membership(Base):
    __tablename__ = "world_memberships"
    world_id: Mapped[UUID] = mapped_column(ForeignKey("worlds.id"), primary_key=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    faction: Mapped[str] = mapped_column(String(32))
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
