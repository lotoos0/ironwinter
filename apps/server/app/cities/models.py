from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class City(Base):
    __tablename__ = "cities"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "account_id"],
                             ["world_memberships.world_id", "world_memberships.account_id"]),
        UniqueConstraint("world_id", "id"),
        UniqueConstraint("world_id", "account_id"),
        CheckConstraint("population >= 0 AND workforce >= 0 AND workforce <= population",
                        name="city_population"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    world_id: Mapped[UUID]
    account_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(64))
    population: Mapped[int] = mapped_column(default=100)
    workforce: Mapped[int] = mapped_column(default=60)


class Plot(Base):
    __tablename__ = "plots"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "city_id"], ["cities.world_id", "cities.id"]),
        CheckConstraint("number BETWEEN 0 AND 11 AND ring BETWEEN 1 AND 3", name="plot_bounds"),
        CheckConstraint("level BETWEEN 0 AND 20", name="plot_level"),
        CheckConstraint("(building IS NULL AND level=0) OR building IS NOT NULL",
                        name="plot_occupancy"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    ring: Mapped[int]
    building: Mapped[str | None] = mapped_column(String(40))
    level: Mapped[int]


class Balance(Base):
    __tablename__ = "resource_balances"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "city_id"], ["cities.world_id", "cities.id"]),
        CheckConstraint("amount >= 0", name="balance_nonnegative"),
        CheckConstraint("resource IN ('coal','oil','ore','steel','fuel','food','components','credits')",
                        name="balance_resource"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID] = mapped_column(primary_key=True)
    resource: Mapped[str] = mapped_column(String(16), primary_key=True)
    amount: Mapped[int] = mapped_column(BigInteger)


class Ledger(Base):
    __tablename__ = "resource_ledger"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "city_id", "resource"],
                             ["resource_balances.world_id", "resource_balances.city_id",
                              "resource_balances.resource"]),
        Index("ix_ledger_city_time", "world_id", "city_id", "game_us", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    world_id: Mapped[UUID]
    city_id: Mapped[UUID]
    resource: Mapped[str] = mapped_column(String(16))
    delta: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(String(32))
    correlation_id: Mapped[UUID]
    game_us: Mapped[int] = mapped_column(BigInteger)
