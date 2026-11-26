"""Durable, private telegraphed raids; the shared world queue owns advancement."""
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.combat import models as battle_models  # noqa: F401 - standalone worker foreign keys


class Raid(Base):
    __tablename__ = "npc_raids"
    __table_args__ = (
        ForeignKeyConstraint(["world_id","city_id","account_id"],["cities.world_id","cities.id","cities.account_id"]),
        ForeignKeyConstraint(["world_id","camp_id"],["npc_camps.world_id","npc_camps.id"]),
        ForeignKeyConstraint(["world_id","battle_id"],["battles.world_id","battles.id"]),
        UniqueConstraint("world_id","city_id","sequence"),
        CheckConstraint("phase IN ('watching','warning','outbound','returning','completed')",name="raid_phase"),
        CheckConstraint("sequence >= 0 AND due_us >= changed_us AND changed_us >= 0",name="raid_time"),
        Index("ix_raids_due","world_id","phase","due_us","id"),
        Index("ix_raid_city_active","world_id","city_id",unique=True,postgresql_where=text("phase <> 'completed'")),
        Index("ix_raid_camp_active","world_id","camp_id",unique=True,postgresql_where=text("phase <> 'completed' AND camp_id IS NOT NULL")),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    sequence: Mapped[int]
    phase: Mapped[Literal["watching","warning","outbound","returning","completed"]] = mapped_column(String(16))
    changed_us: Mapped[int] = mapped_column(BigInteger)
    due_us: Mapped[int] = mapped_column(BigInteger)
    camp_id: Mapped[UUID | None]
    generation: Mapped[int | None]
    origin: Mapped[dict[str,int]] = mapped_column(JSONB,default=dict,server_default=text("'{}'::jsonb"))
    units: Mapped[list[dict[str,Any]]] = mapped_column(JSONB,default=list,server_default=text("'[]'::jsonb"))
    plan: Mapped[dict[str,Any]] = mapped_column(JSONB,default=dict,server_default=text("'{}'::jsonb"))
    plan_hash: Mapped[str | None] = mapped_column(String(64))
    supplies: Mapped[dict[str,int]] = mapped_column(JSONB,default=dict,server_default=text("'{}'::jsonb"))
    loot: Mapped[dict[str,int]] = mapped_column(JSONB,default=dict,server_default=text("'{}'::jsonb"))
    battle_id: Mapped[UUID | None]
    outcome: Mapped[str] = mapped_column(String(24),default="",server_default="")
