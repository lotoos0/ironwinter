from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class CityPosition(Base):
    __tablename__ = "city_positions"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "city_id", "account_id"], ["cities.world_id", "cities.id", "cities.account_id"]),
        UniqueConstraint("world_id", "x", "y"),
        UniqueConstraint("world_id", "account_id"),
        CheckConstraint("x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255", name="city_position_bounds"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID]
    x: Mapped[int]
    y: Mapped[int]


class Observation(Base):
    __tablename__ = "map_observations"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "account_id"], ["world_memberships.world_id", "world_memberships.account_id"]),
        CheckConstraint("x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255 AND observed_us >= 0", name="observation_bounds"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID] = mapped_column(primary_key=True)
    x: Mapped[int] = mapped_column(primary_key=True)
    y: Mapped[int] = mapped_column(primary_key=True)
    observed_us: Mapped[int] = mapped_column(BigInteger)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
