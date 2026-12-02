"""Immutable joining boundary; never reconstruct simulation time from wall time."""
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ProtectionAnchor(Base):
    __tablename__ = 'protection_anchors'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'city_id', 'account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        CheckConstraint('started_us>=0 AND beginner_until_us>started_us', name='protection_anchor_time'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    started_us: Mapped[int] = mapped_column(BigInteger)
    beginner_until_us: Mapped[int] = mapped_column(BigInteger)
