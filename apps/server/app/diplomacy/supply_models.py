"""Append-only recipient-issued consent for one mission and one supplier city."""
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SupplyPermit(Base):
    __tablename__ = 'supply_permits'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'recipient_id', 'owner_city_id', 'owner_account_id', 'recipient_kind'],
            ['missions.world_id', 'missions.id', 'missions.city_id', 'missions.account_id', 'missions.kind']),
        ForeignKeyConstraint(['world_id', 'beneficiary_city_id', 'beneficiary_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        UniqueConstraint('world_id', 'revision', name='uq_supply_permit_revision'),
        UniqueConstraint('world_id', 'id', 'recipient_id', 'beneficiary_city_id', name='uq_supply_permit_target'),
        CheckConstraint("recipient_kind<>'field_supply' AND owner_city_id<>beneficiary_city_id "
            'AND owner_account_id<>beneficiary_account_id AND issued_us>=0 AND revision>=0',
            name='supply_permit_scope'),
        Index('ix_supply_permit_current', 'world_id', 'recipient_id', 'beneficiary_city_id', 'revision'),
        Index('ix_supply_permit_owner', 'world_id', 'owner_city_id', 'revision'),
        Index('ix_supply_permit_beneficiary', 'world_id', 'beneficiary_city_id', 'revision'),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    recipient_id: Mapped[UUID]
    recipient_kind: Mapped[str] = mapped_column(String(16))
    owner_city_id: Mapped[UUID]
    owner_account_id: Mapped[UUID]
    beneficiary_city_id: Mapped[UUID]
    beneficiary_account_id: Mapped[UUID]
    allowed: Mapped[bool] = mapped_column(Boolean)
    issued_us: Mapped[int] = mapped_column(BigInteger)
    revision: Mapped[int] = mapped_column(BigInteger)
