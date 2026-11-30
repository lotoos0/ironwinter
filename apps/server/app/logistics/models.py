"""Owned physical track reservations/commissioned edges, tied to durable city work."""
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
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


class RailWorkEdge(Base):
    """Immutable job provenance; cancelled unbuilt geometry may no longer exist.

    A legacy_unavailable marker explicitly records missing pre-migration history,
    rather than fabricating an empty edge list or a guessed repair snapshot.
    """
    __tablename__ = 'rail_work_edges'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'city_id', 'account_id'],
                             ['cities.world_id', 'cities.id', 'cities.account_id']),
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'city_id', 'job_id', 'job_kind'],
                             ['jobs.world_id', 'jobs.city_id', 'jobs.id', 'jobs.kind']),
        UniqueConstraint('world_id', 'job_id', 'track_id', name='uq_rail_work_track'),
        CheckConstraint("ordinal BETWEEN 0 AND 63 AND job_kind IN ('rail','rail_repair')", name='rail_work_kind'),
        CheckConstraint("(snapshot_status='legacy_unavailable' AND ordinal=0 AND track_id IS NULL "
            'AND a_x IS NULL AND a_y IS NULL AND b_x IS NULL AND b_y IS NULL AND condition_before IS NULL) '
            "OR (snapshot_status='recorded' AND track_id IS NOT NULL AND a_x IS NOT NULL AND a_y IS NOT NULL "
            'AND b_x IS NOT NULL AND b_y IS NOT NULL AND condition_before IS NOT NULL '
            'AND condition_before BETWEEN 0 AND 1000 AND a_x BETWEEN 0 AND 255 AND a_y BETWEEN 0 AND 255 '
            'AND b_x BETWEEN 0 AND 255 AND b_y BETWEEN 0 AND 255 AND abs(a_x-b_x)+abs(a_y-b_y)=1 '
            'AND (a_x<b_x OR (a_x=b_x AND a_y<b_y)))', name='rail_work_snapshot'),
        Index('ix_rail_work_owner', 'world_id', 'city_id', 'job_id'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    job_id: Mapped[UUID] = mapped_column(primary_key=True)
    ordinal: Mapped[int] = mapped_column(primary_key=True)
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    job_kind: Mapped[str] = mapped_column(String(20))
    snapshot_status: Mapped[str] = mapped_column(String(24))
    track_id: Mapped[UUID | None]
    a_x: Mapped[int | None]
    a_y: Mapped[int | None]
    b_x: Mapped[int | None]
    b_y: Mapped[int | None]
    condition_before: Mapped[int | None]


class RailPermit(Base):
    """Append-only explicit consent; latest world revision determines current rights."""
    __tablename__ = 'rail_permits'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'owner_city_id', 'owner_account_id'],
                             ['cities.world_id', 'cities.id', 'cities.account_id']),
        ForeignKeyConstraint(['world_id', 'beneficiary_city_id', 'beneficiary_account_id'],
                             ['cities.world_id', 'cities.id', 'cities.account_id']),
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        UniqueConstraint('world_id', 'revision', name='uq_rail_permit_revision'),
        CheckConstraint("scope IN ('network','endpoint') AND owner_city_id<>beneficiary_city_id "
                        'AND owner_account_id<>beneficiary_account_id AND issued_us>=0 AND revision>=0',
                        name='rail_permit_scope'),
        Index('ix_rail_permit_current', 'world_id', 'owner_city_id', 'beneficiary_city_id', 'scope', 'revision'),
        Index('ix_rail_permit_recipient', 'world_id', 'beneficiary_city_id', 'revision'),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    owner_city_id: Mapped[UUID]
    owner_account_id: Mapped[UUID]
    beneficiary_city_id: Mapped[UUID]
    beneficiary_account_id: Mapped[UUID]
    scope: Mapped[str] = mapped_column(String(16))
    allowed: Mapped[bool] = mapped_column(Boolean)
    issued_us: Mapped[int] = mapped_column(BigInteger)
    revision: Mapped[int] = mapped_column(BigInteger)
