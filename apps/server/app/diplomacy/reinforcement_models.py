"""Recipient-issued append-only rights; never ownership of a foreign army."""
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ReinforcementPermit(Base):
    __tablename__ = 'reinforcement_permits'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'recipient_city_id', 'recipient_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        ForeignKeyConstraint(['world_id', 'provider_city_id', 'provider_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        UniqueConstraint('world_id', 'revision', name='uq_reinforcement_permit_revision'),
        UniqueConstraint('world_id', 'id', 'recipient_city_id', 'provider_city_id', name='uq_reinforcement_permit_scope'),
        CheckConstraint('recipient_city_id<>provider_city_id AND recipient_account_id<>provider_account_id '
            'AND issued_us>=0 AND revision>=0', name='reinforcement_permit_bounds'),
        Index('ix_reinforcement_permit_pair', 'world_id', 'recipient_city_id', 'provider_city_id', 'revision'),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    recipient_city_id: Mapped[UUID]
    recipient_account_id: Mapped[UUID]
    provider_city_id: Mapped[UUID]
    provider_account_id: Mapped[UUID]
    allowed: Mapped[bool] = mapped_column(Boolean)
    issued_us: Mapped[int] = mapped_column(BigInteger)
    revision: Mapped[int] = mapped_column(BigInteger)
