"""Owned physical track reservations/commissioned edges, tied to durable city work."""
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class RailTrack(Base):
    __tablename__ = 'rail_tracks'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'city_id', 'account_id'],
                             ['cities.world_id', 'cities.id', 'cities.account_id']),
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'city_id', 'job_id'], ['jobs.world_id', 'jobs.city_id', 'jobs.id']),
        UniqueConstraint('world_id', 'a_x', 'a_y', 'b_x', 'b_y', name='uq_rail_physical_edge'),
        UniqueConstraint('world_id', 'id', name='uq_rail_world_id'),
        CheckConstraint('a_x BETWEEN 0 AND 255 AND a_y BETWEEN 0 AND 255 '
                        'AND b_x BETWEEN 0 AND 255 AND b_y BETWEEN 0 AND 255 '
                        'AND abs(a_x-b_x)+abs(a_y-b_y)=1 '
                        'AND (a_x<b_x OR (a_x=b_x AND a_y<b_y))', name='rail_edge_geometry'),
        CheckConstraint('condition BETWEEN 0 AND 1000 AND created_us>=0', name='rail_condition'),
        CheckConstraint('(commissioned_us IS NULL AND job_id IS NOT NULL AND condition=0) '
                        'OR (commissioned_us IS NOT NULL AND commissioned_us>=created_us)',
                        name='rail_commissioning'),
        Index('ix_rail_owner', 'world_id', 'city_id', 'id'),
        Index('ix_rail_job', 'world_id', 'job_id'),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    a_x: Mapped[int]
    a_y: Mapped[int]
    b_x: Mapped[int]
    b_y: Mapped[int]
    condition: Mapped[int]
    created_us: Mapped[int] = mapped_column(BigInteger)
    commissioned_us: Mapped[int | None] = mapped_column(BigInteger)
    job_id: Mapped[UUID | None]
