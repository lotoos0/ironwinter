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


class ReinforcementOrder(Base):
    __tablename__ = 'reinforcement_orders'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'mission_id', 'city_id', 'account_id', 'army_id', 'catalog_id',
            'mission_kind', 'issued_us', 'plan_hash'], ['missions.world_id', 'missions.id', 'missions.city_id',
            'missions.account_id', 'missions.army_id', 'missions.catalog_id', 'missions.kind', 'missions.started_us', 'missions.plan_hash']),
        ForeignKeyConstraint(['world_id', 'permission_id', 'recipient_city_id', 'city_id'],
            ['reinforcement_permits.world_id', 'reinforcement_permits.id',
                'reinforcement_permits.recipient_city_id', 'reinforcement_permits.provider_city_id']),
        ForeignKeyConstraint(['world_id', 'recipient_city_id', 'recipient_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        CheckConstraint("mission_kind='reinforce' AND city_id<>recipient_city_id AND account_id<>recipient_account_id "
            'AND x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255 AND station_seconds BETWEEN 0 AND 86400 AND issued_us>=0',
            name='reinforcement_order_bounds'),
        Index('ix_reinforcement_order_recipient', 'world_id', 'recipient_city_id', 'issued_us'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    army_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    mission_kind: Mapped[str] = mapped_column(String(16), default='reinforce', server_default='reinforce')
    issued_us: Mapped[int] = mapped_column(BigInteger)
    plan_hash: Mapped[str] = mapped_column(String(64))
    permission_id: Mapped[UUID]
    recipient_city_id: Mapped[UUID]
    recipient_account_id: Mapped[UUID]
    x: Mapped[int]
    y: Mapped[int]
    station_seconds: Mapped[int]


class ReinforcementStation(Base):
    __tablename__ = 'reinforcement_stations'
    __table_args__ = (
        UniqueConstraint('world_id', 'mission_id', 'arrived_us', 'expires_us', name='uq_reinforcement_supply_window'),
        ForeignKeyConstraint(['world_id', 'mission_id'], ['reinforcement_orders.world_id', 'reinforcement_orders.mission_id']),
        CheckConstraint('(arrived_us IS NULL AND expires_us IS NULL) OR '
            '(arrived_us IS NOT NULL AND expires_us IS NOT NULL AND arrived_us>=0 AND expires_us>=arrived_us)',
            name='reinforcement_station_window'),
        CheckConstraint("(closed_us IS NULL AND outcome IS NULL) OR (closed_us IS NOT NULL AND outcome IS NOT NULL "
            "AND closed_us>=0 AND outcome IN ('expired','blocked','recalled','lost','dismissed','retreated') "
            'AND (arrived_us IS NULL OR closed_us BETWEEN arrived_us AND expires_us))', name='reinforcement_station_close'),
        CheckConstraint("outcome IS DISTINCT FROM 'expired' OR (expires_us IS NOT NULL AND closed_us=expires_us)",
            name='reinforcement_station_expiry'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    arrived_us: Mapped[int | None] = mapped_column(BigInteger)
    expires_us: Mapped[int | None] = mapped_column(BigInteger)
    closed_us: Mapped[int | None] = mapped_column(BigInteger)
    outcome: Mapped[str | None] = mapped_column(String(24))


class ReinforcementDismissal(Base):
    __tablename__ = 'reinforcement_dismissals'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'mission_id'], ['reinforcement_orders.world_id', 'reinforcement_orders.mission_id']),
        ForeignKeyConstraint(['world_id', 'recipient_city_id', 'recipient_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        CheckConstraint('issued_us>=0 AND revision>=0', name='reinforcement_dismissal_bounds'),
        UniqueConstraint('world_id', 'revision', name='uq_reinforcement_dismissal_revision'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    recipient_city_id: Mapped[UUID]
    recipient_account_id: Mapped[UUID]
    issued_us: Mapped[int] = mapped_column(BigInteger)
    revision: Mapped[int] = mapped_column(BigInteger)
