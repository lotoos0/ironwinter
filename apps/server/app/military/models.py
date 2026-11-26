from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Army(Base):
    __tablename__ = "armies"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "city_id", "account_id"], ["cities.world_id", "cities.id", "cities.account_id"]),
        UniqueConstraint("world_id", "id"),
        UniqueConstraint("world_id", "id", "city_id", "account_id", name="uq_army_owner"),
        CheckConstraint("kind IN ('garrison','field')", name="army_kind"),
        CheckConstraint("status IN ('stationed','deployed')", name="army_status"),
        Index("ix_armies_city", "world_id", "city_id", "id"),
        Index("ix_army_garrison", "world_id", "city_id", unique=True, postgresql_where=text("kind = 'garrison'")),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    world_id: Mapped[UUID]
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="stationed", server_default="stationed")


class UnitStack(Base):
    __tablename__ = "unit_stacks"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "army_id"], ["armies.world_id", "armies.id"]),
        CheckConstraint("count BETWEEN 0 AND 1000000", name="unit_stack_count"),
        CheckConstraint("wound_milli >= 0 AND (count > 0 OR wound_milli = 0)", name="unit_stack_wound"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    army_id: Mapped[UUID] = mapped_column(primary_key=True)
    unit: Mapped[str] = mapped_column(String(40), primary_key=True)
    count: Mapped[int]
    wound_milli: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


class UnitLedger(Base):
    __tablename__ = "unit_ledger"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "army_id", "unit"],
                             ["unit_stacks.world_id", "unit_stacks.army_id", "unit_stacks.unit"]),
        Index("ix_unit_ledger_army_time", "world_id", "army_id", "game_us", "id"),
        CheckConstraint("delta <> 0 AND game_us >= 0", name="unit_ledger_bounds"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    world_id: Mapped[UUID]
    army_id: Mapped[UUID]
    unit: Mapped[str] = mapped_column(String(40))
    delta: Mapped[int]
    reason: Mapped[str] = mapped_column(String(32))
    correlation_id: Mapped[UUID]
    game_us: Mapped[int] = mapped_column(BigInteger)
