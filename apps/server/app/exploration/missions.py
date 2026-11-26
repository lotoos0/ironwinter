"""Durable mission queue; each next tile is a transactional simulation boundary."""
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Mission(Base):
    __tablename__ = "missions"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "army_id", "city_id", "account_id"],
                             ["armies.world_id", "armies.id", "armies.city_id", "armies.account_id"]),
        CheckConstraint("kind = 'scout' AND status IN ('outbound','returning','completed')", name="mission_state"),
        CheckConstraint("started_us >= 0 AND settled_us >= started_us AND due_us >= settled_us AND step >= 0", name="mission_time"),
        Index("ix_missions_due", "world_id", "status", "due_us", "id"),
        Index("ix_missions_city", "world_id", "city_id", "started_us", "id"),
        Index("ix_mission_army_active", "world_id", "army_id", unique=True,
              postgresql_where=text("status <> 'completed'")),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    army_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64), ForeignKey("catalog_versions.id"))
    kind: Mapped[Literal["scout"]] = mapped_column(String(16))
    status: Mapped[Literal["outbound", "returning", "completed"]] = mapped_column(String(16))
    started_us: Mapped[int] = mapped_column(BigInteger)
    settled_us: Mapped[int] = mapped_column(BigInteger)
    due_us: Mapped[int] = mapped_column(BigInteger)
    step: Mapped[int]
    plan: Mapped[dict[str, Any]] = mapped_column(JSONB)
    plan_hash: Mapped[str] = mapped_column(String(64))
    supplies: Mapped[dict[str, int]] = mapped_column(JSONB)
    returned: Mapped[dict[str, int]] = mapped_column(JSONB)
