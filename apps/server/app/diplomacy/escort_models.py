"""Append-only convoy-owner authorization for one exact provider city."""
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class EscortPermit(Base):
    __tablename__ = 'escort_permits'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'convoy_mission_id', 'owner_city_id', 'owner_account_id', 'convoy_kind'],
            ['missions.world_id', 'missions.id', 'missions.city_id', 'missions.account_id', 'missions.kind']),
        ForeignKeyConstraint(['world_id', 'provider_city_id', 'provider_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        UniqueConstraint('world_id', 'revision', name='uq_escort_permit_revision'),
        UniqueConstraint('world_id', 'id', 'convoy_mission_id', 'provider_city_id', name='uq_escort_permit_scope'),
        CheckConstraint("convoy_kind IN ('market_delivery','field_supply','outpost_found','outpost_supply',"
            "'outpost_collect','outpost_upgrade') AND issued_us>=0 AND revision>=0 AND "
            '(owner_city_id=provider_city_id)=(owner_account_id=provider_account_id)', name='escort_permit_scope'),
        Index('ix_escort_permit_pair', 'world_id', 'convoy_mission_id', 'provider_city_id', 'revision'),
        Index('ix_escort_permit_owner', 'world_id', 'owner_city_id', 'revision'),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    convoy_mission_id: Mapped[UUID]
    convoy_kind: Mapped[str] = mapped_column(String(16))
    owner_city_id: Mapped[UUID]
    owner_account_id: Mapped[UUID]
    provider_city_id: Mapped[UUID]
    provider_account_id: Mapped[UUID]
    allowed: Mapped[bool] = mapped_column(Boolean)
    issued_us: Mapped[int] = mapped_column(BigInteger)
    revision: Mapped[int] = mapped_column(BigInteger)


class EscortOrder(Base):
    __tablename__ = 'escort_orders'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'mission_id', 'city_id', 'account_id', 'army_id', 'catalog_id',
            'mission_kind', 'issued_us', 'plan_hash'], ['missions.world_id', 'missions.id', 'missions.city_id',
            'missions.account_id', 'missions.army_id', 'missions.catalog_id', 'missions.kind', 'missions.started_us', 'missions.plan_hash']),
        ForeignKeyConstraint(['world_id', 'permission_id', 'convoy_mission_id', 'city_id'],
            ['escort_permits.world_id', 'escort_permits.id', 'escort_permits.convoy_mission_id', 'escort_permits.provider_city_id']),
        ForeignKeyConstraint(['world_id', 'convoy_mission_id', 'convoy_city_id', 'convoy_account_id', 'convoy_army_id',
            'catalog_id', 'convoy_kind', 'convoy_started_us', 'convoy_plan_hash'],
            ['missions.world_id', 'missions.id', 'missions.city_id', 'missions.account_id', 'missions.army_id',
                'missions.catalog_id', 'missions.kind', 'missions.started_us', 'missions.plan_hash']),
        CheckConstraint("mission_kind='escort' AND mission_id<>convoy_mission_id AND army_id<>convoy_army_id "
            "AND issued_us>=0 AND convoy_step>=0 AND convoy_settled_us>=convoy_started_us "
            "AND convoy_due_us>convoy_settled_us AND convoy_status IN ('outbound','returning') "
            'AND x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255', name='escort_order_bounds'),
        Index('ix_escort_order_convoy', 'world_id', 'convoy_mission_id', 'issued_us'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    army_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    mission_kind: Mapped[str] = mapped_column(String(16), default='escort', server_default='escort')
    issued_us: Mapped[int] = mapped_column(BigInteger)
    plan_hash: Mapped[str] = mapped_column(String(64))
    permission_id: Mapped[UUID]
    convoy_mission_id: Mapped[UUID]
    convoy_city_id: Mapped[UUID]
    convoy_account_id: Mapped[UUID]
    convoy_army_id: Mapped[UUID]
    convoy_kind: Mapped[str] = mapped_column(String(16))
    convoy_started_us: Mapped[int] = mapped_column(BigInteger)
    convoy_plan_hash: Mapped[str] = mapped_column(String(64))
    convoy_route_hash: Mapped[str] = mapped_column(String(64))
    convoy_step: Mapped[int]
    convoy_settled_us: Mapped[int] = mapped_column(BigInteger)
    convoy_due_us: Mapped[int] = mapped_column(BigInteger)
    convoy_status: Mapped[str] = mapped_column(String(16))
    x: Mapped[int]
    y: Mapped[int]
