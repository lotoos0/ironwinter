from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger, CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, String, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "city_id", "plot_number"],
                             ["plots.world_id", "plots.city_id", "plots.number"]),
        CheckConstraint("status IN ('active','completed','cancelled')", name="job_status"),
        CheckConstraint("target_level BETWEEN 1 AND 20 AND due_us > started_us", name="job_bounds"),
        CheckConstraint("kind IN ('construction','repair','recruitment','research','rail','rail_repair')", name="job_kind"),
        CheckConstraint("remaining_work_us IS NULL OR remaining_work_us >= 0", name="job_work"),
        Index("ix_jobs_active_plot", "world_id", "city_id", "plot_number", unique=True,
              postgresql_where=text("status = 'active' AND kind IN ('construction','repair')")),
        Index("ix_jobs_active_recruitment", "world_id", "city_id", "plot_number", unique=True,
              postgresql_where=text("status = 'active' AND kind = 'recruitment'")),
        CheckConstraint("work_residual >= 0 AND work_residual < 1000000000", name="job_work_residual"),
        CheckConstraint("(kind = 'recruitment' AND unit IS NOT NULL AND unit_count BETWEEN 1 AND 1000 AND reserved_manpower > 0)"
                        " OR (kind <> 'recruitment' AND unit IS NULL AND unit_count = 0 AND reserved_manpower = 0)",
                        name="job_recruitment_fields"),
        CheckConstraint("(kind = 'research' AND technology IS NOT NULL) OR (kind <> 'research' AND technology IS NULL)", name="job_technology_fields"),
        Index("ix_jobs_active_research", "world_id", "city_id", unique=True,
              postgresql_where=text("status = 'active' AND kind = 'research'")),
        Index("ix_jobs_technology", "world_id", "city_id", "technology", unique=True,
              postgresql_where=text("kind = 'research' AND status IN ('active','completed')")),
        Index("ix_jobs_world_id", "world_id", "id", unique=True),
        Index("ix_jobs_world_city_id", "world_id", "city_id", "id", unique=True),
        Index("ix_jobs_world_city_kind", "world_id", "city_id", "id", "kind", unique=True),
        Index("ix_jobs_active_rail", "world_id", "city_id", "plot_number", unique=True,
              postgresql_where=text("status = 'active' AND kind IN ('rail','rail_repair')")),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    world_id: Mapped[UUID]
    city_id: Mapped[UUID]
    plot_number: Mapped[int]
    building: Mapped[str] = mapped_column(String(40))
    target_level: Mapped[int]
    status: Mapped[str] = mapped_column(String(16))
    started_us: Mapped[int] = mapped_column(BigInteger)
    due_us: Mapped[int] = mapped_column(BigInteger)
    cost: Mapped[dict[str, int]] = mapped_column(JSONB)
    kind: Mapped[str] = mapped_column(String(20), default="construction", server_default="construction")
    remaining_work_us: Mapped[int | None] = mapped_column(BigInteger)
    paused_reason: Mapped[str | None] = mapped_column(String(32))
    technology: Mapped[str | None] = mapped_column(String(40))
    unit: Mapped[str | None] = mapped_column(String(40))
    unit_count: Mapped[int] = mapped_column(default=0, server_default="0")
    reserved_manpower: Mapped[int] = mapped_column(default=0, server_default="0")
    work_residual: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


class ScheduledEvent(Base):
    __tablename__ = "events"
    __table_args__ = (
        ForeignKeyConstraint(["world_id", "job_id"], ["jobs.world_id", "jobs.id"]),
        Index("ix_events_due", "world_id", "done", "due_us", "priority", "id"),
        CheckConstraint("due_us >= 0", name="event_due"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    world_id: Mapped[UUID] = mapped_column(ForeignKey("worlds.id"))
    job_id: Mapped[UUID]
    due_us: Mapped[int] = mapped_column(BigInteger)
    priority: Mapped[int] = mapped_column(default=0)
    done: Mapped[bool] = mapped_column(default=False)


class Receipt(Base):
    __tablename__ = "command_receipts"
    account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    key: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID] = mapped_column(ForeignKey("worlds.id"), index=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict[str, Any]] = mapped_column(JSONB)


class Outbox(Base):
    __tablename__ = "outbox"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    world_id: Mapped[UUID] = mapped_column(ForeignKey("worlds.id"), index=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    revision: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    published: Mapped[bool] = mapped_column(default=False, index=True)
