"""Current alliance state and immutable command history."""
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Alliance(Base):
    __tablename__ = 'alliances'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'leader_id'], ['cities.world_id', 'cities.id']),
        UniqueConstraint('world_id', 'name_key', name='uq_alliance_name'),
        CheckConstraint('revision > 0 AND length(name) >= 3 AND length(name_key) >= 3'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    catalog_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(48))
    name_key: Mapped[str] = mapped_column(String(144))
    leader_id: Mapped[UUID]
    revision: Mapped[int] = mapped_column(BigInteger)
    disbanded: Mapped[bool]


class AttackWave(Base):
    __tablename__ = 'alliance_attack_waves'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'mission_id'], ['city_attacks.world_id', 'city_attacks.mission_id']),
        ForeignKeyConstraint(['world_id', 'alliance_id', 'roster_revision'],
            ['alliance_events.world_id', 'alliance_events.alliance_id', 'alliance_events.revision']),
        UniqueConstraint('world_id', 'operation_id', 'city_id', name='uq_wave_city'),
        Index('ix_wave_target', 'world_id', 'alliance_id', 'roster_revision', 'target_id', 'is_lead', 'arrival_us'),
        CheckConstraint('arrival_us > 0 AND city_id <> target_id'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    operation_id: Mapped[UUID]
    alliance_id: Mapped[UUID]
    roster_revision: Mapped[int] = mapped_column(BigInteger)
    city_id: Mapped[UUID]
    target_id: Mapped[UUID]
    is_lead: Mapped[bool]
    arrival_us: Mapped[int] = mapped_column(BigInteger)


class AllianceRailGrant(Base):
    __tablename__ = 'alliance_rail_grants'
    __table_args__ = (
        ForeignKeyConstraint(['permit_id'], ['rail_permits.id']),
        ForeignKeyConstraint(['world_id', 'alliance_id', 'roster_revision'],
            ['alliance_events.world_id', 'alliance_events.alliance_id', 'alliance_events.revision']),
    )
    permit_id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    alliance_id: Mapped[UUID]
    roster_revision: Mapped[int] = mapped_column(BigInteger)


class TreasuryEntry(Base):
    __tablename__ = 'treasury_ledger'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'alliance_id'], ['alliances.world_id', 'alliances.id']),
        ForeignKeyConstraint(['world_id', 'actor_id', 'account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        ForeignKeyConstraint(['world_id', 'city_id'], ['cities.world_id', 'cities.id']),
        ForeignKeyConstraint(['ledger_id'], ['resource_ledger.id']),
        UniqueConstraint('ledger_id', name='uq_treasury_city_entry'),
        CheckConstraint('revision > 0 AND roster_revision > 0 AND game_us >= 0 AND delta <> 0 '
                        'AND balance BETWEEN 0 AND 9007199254740991 AND (delta < 0 OR city_id = actor_id)'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    alliance_id: Mapped[UUID] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    roster_revision: Mapped[int] = mapped_column(BigInteger)
    account_id: Mapped[UUID]
    actor_id: Mapped[UUID]
    city_id: Mapped[UUID]
    ledger_id: Mapped[UUID]
    game_us: Mapped[int] = mapped_column(BigInteger)
    delta: Mapped[int] = mapped_column(BigInteger)
    balance: Mapped[int] = mapped_column(BigInteger)


class AllianceMember(Base):
    __tablename__ = 'alliance_members'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'alliance_id'], ['alliances.world_id', 'alliances.id']),
        ForeignKeyConstraint(['world_id', 'city_id'], ['cities.world_id', 'cities.id']),
        UniqueConstraint('world_id', 'alliance_id', 'city_id', name='uq_alliance_member_scope'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID] = mapped_column(primary_key=True)
    alliance_id: Mapped[UUID]
    officer: Mapped[bool]


class AllianceInvite(Base):
    __tablename__ = 'alliance_invites'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'alliance_id', 'issuer_id'],
            ['alliance_members.world_id', 'alliance_members.alliance_id', 'alliance_members.city_id']),
        ForeignKeyConstraint(['world_id', 'recipient_id'], ['cities.world_id', 'cities.id']),
        UniqueConstraint('world_id', 'alliance_id', 'recipient_id', name='uq_alliance_invite'),
        CheckConstraint('issuer_id <> recipient_id'),
        Index('ix_alliance_incoming', 'world_id', 'recipient_id', 'id'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    alliance_id: Mapped[UUID]
    issuer_id: Mapped[UUID]
    recipient_id: Mapped[UUID]


class SharedObservation(Base):
    """One frozen, explicitly addressed map report per active member pair."""
    __tablename__ = 'alliance_observations'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'alliance_id', 'sender_id'],
            ['alliance_members.world_id', 'alliance_members.alliance_id', 'alliance_members.city_id'],
            ondelete='CASCADE'),
        ForeignKeyConstraint(['world_id', 'alliance_id', 'recipient_id'],
            ['alliance_members.world_id', 'alliance_members.alliance_id', 'alliance_members.city_id'],
            ondelete='CASCADE'),
        ForeignKeyConstraint(['world_id', 'sender_id', 'account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        ForeignKeyConstraint(['world_id', 'account_id', 'x', 'y'],
            ['map_observations.world_id', 'map_observations.account_id', 'map_observations.x', 'map_observations.y']),
        CheckConstraint('sender_id <> recipient_id AND observed_us >= 0 AND shared_us >= observed_us AND revision > 0'),
        Index('ix_alliance_intel_recipient', 'world_id', 'recipient_id', 'sender_id'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    sender_id: Mapped[UUID] = mapped_column(primary_key=True)
    recipient_id: Mapped[UUID] = mapped_column(primary_key=True)
    alliance_id: Mapped[UUID]
    account_id: Mapped[UUID]
    revision: Mapped[int] = mapped_column(BigInteger)
    x: Mapped[int]
    y: Mapped[int]
    observed_us: Mapped[int] = mapped_column(BigInteger)
    shared_us: Mapped[int] = mapped_column(BigInteger)
    terrain: Mapped[str] = mapped_column(String(64))
    resource: Mapped[str | None] = mapped_column(String(64))
    city_name: Mapped[str | None] = mapped_column(String(64))
    camp_kind: Mapped[str | None] = mapped_column(String(64))
    outpost_name: Mapped[str | None] = mapped_column(String(64))


class AllianceEvent(Base):
    __tablename__ = 'alliance_events'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'alliance_id'], ['alliances.world_id', 'alliances.id']),
        ForeignKeyConstraint(['world_id', 'actor_id', 'account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        ForeignKeyConstraint(['world_id', 'target_id'], ['cities.world_id', 'cities.id']),
        CheckConstraint('revision > 0 AND issued_us >= 0 AND world_revision > 0'),
        CheckConstraint("action IN ('create','invite','accept','decline','withdraw','promote','demote',"
                        "'transfer','remove','leave','disband')"),
        CheckConstraint("(action IN ('invite','accept','decline','withdraw')) = (invitation_id IS NOT NULL)"),
        CheckConstraint("(action IN ('invite','promote','demote','transfer','remove')) = (target_id IS NOT NULL)"),
        CheckConstraint("(revision = 1) = (action = 'create')"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    alliance_id: Mapped[UUID] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    world_revision: Mapped[int] = mapped_column(BigInteger)
    issued_us: Mapped[int] = mapped_column(BigInteger)
    actor_id: Mapped[UUID]
    account_id: Mapped[UUID]
    action: Mapped[str] = mapped_column(String(16))
    target_id: Mapped[UUID | None]
    invitation_id: Mapped[UUID | None]
