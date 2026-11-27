from typing import Any, Literal
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Camp(Base):
    __tablename__ = "npc_camps"
    __table_args__ = (
        UniqueConstraint("world_id","id"), UniqueConstraint("world_id","x","y"),
        CheckConstraint("kind IN ('raider_camp','abandoned_depot','automaton_site','industrial_colossus') AND phase IN ('active','ruins')", name="camp_state"),
        CheckConstraint("x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255 AND stage BETWEEN 1 AND 10 AND generation >= 0", name="camp_bounds"),
        CheckConstraint("changed_us >= 0 AND (next_us IS NULL OR next_us > changed_us)", name="camp_time"),
        Index("ix_camps_world_due","world_id","next_us","id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID] = mapped_column(ForeignKey("worlds.id"))
    kind: Mapped[str] = mapped_column(String(32))
    x: Mapped[int]
    y: Mapped[int]
    phase: Mapped[Literal["active","ruins"]] = mapped_column(String(16))
    stage: Mapped[int]
    generation: Mapped[int]
    changed_us: Mapped[int] = mapped_column(BigInteger)
    next_us: Mapped[int | None] = mapped_column(BigInteger)
    units: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    loot: Mapped[dict[str,int]] = mapped_column(JSONB)
    salvage: Mapped[dict[str,int]] = mapped_column(JSONB,default=dict,server_default="{}")
