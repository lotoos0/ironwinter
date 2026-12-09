"""Durable bounded runtime window for an immutable accepted interception."""
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class InterceptionPatrol(Base):
    __tablename__ = 'interception_patrols'
    __table_args__ = (
        UniqueConstraint('world_id', 'mission_id', 'arrived_us', 'expires_us', name='uq_patrol_supply_window'),
        ForeignKeyConstraint(['world_id', 'mission_id'],
            ['interception_orders.world_id', 'interception_orders.mission_id']),
        CheckConstraint('(arrived_us IS NULL AND expires_us IS NULL) OR '
            '(arrived_us IS NOT NULL AND expires_us IS NOT NULL AND arrived_us>=0 AND expires_us>=arrived_us)',
            name='patrol_window'),
        CheckConstraint("(closed_us IS NULL AND outcome IS NULL) OR (closed_us IS NOT NULL AND outcome IS NOT NULL "
            "AND closed_us>=0 AND outcome IN ('missed','blocked','recalled','lost','battle','interrupted') "
            'AND (arrived_us IS NULL OR closed_us BETWEEN arrived_us AND expires_us) '
            "AND (outcome IN ('recalled','lost','interrupted') OR arrived_us IS NOT NULL))", name='patrol_resolution'),
        CheckConstraint("outcome IS DISTINCT FROM 'missed' OR closed_us=expires_us", name='patrol_missed_deadline'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    arrived_us: Mapped[int | None] = mapped_column(BigInteger)
    expires_us: Mapped[int | None] = mapped_column(BigInteger)
    closed_us: Mapped[int | None] = mapped_column(BigInteger)
    outcome: Mapped[str | None] = mapped_column(String(24))
