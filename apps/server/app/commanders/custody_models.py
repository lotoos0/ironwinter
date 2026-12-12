"""Immutable owned capture facts; expiry is derived from the fixed deadline."""
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.diplomacy import coalition_city_models  # noqa: F401


class CommanderCapture(Base):
    __tablename__ = 'commander_captures'
    __table_args__ = (
        UniqueConstraint('world_id', 'id', 'city_id', 'account_id', 'captor_city_id', 'captor_account_id',
            'captured_us', 'release_due_us', 'ransom_quantity', name='uq_capture_resolution_scope'),
        UniqueConstraint('world_id', 'commander_id', 'losing_battle_id', name='uq_capture_battle_commander'),
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'commander_id', 'city_id', 'account_id'],
            ['commanders.world_id', 'commanders.id', 'commanders.city_id', 'commanders.account_id']),
        ForeignKeyConstraint(['world_id', 'commander_id', 'losing_battle_id'],
            ['commander_rewards.world_id', 'commander_rewards.commander_id', 'commander_rewards.event_id']),
        ForeignKeyConstraint(['world_id', 'losing_battle_id', 'city_id', 'account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        ForeignKeyConstraint(['world_id', 'winning_battle_id', 'captor_city_id', 'captor_account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        ForeignKeyConstraint(['world_id', 'mission_id', 'attacker_battle_id', 'defender_battle_id'],
            ['city_attacks.world_id', 'city_attacks.mission_id', 'city_attacks.attacker_battle_id', 'city_attacks.defender_battle_id']),
        ForeignKeyConstraint(['world_id', 'interception_mission_id', 'attacker_battle_id', 'defender_battle_id'],
            ['interception_battles.world_id', 'interception_battles.mission_id',
             'interception_battles.attacker_battle_id', 'interception_battles.defender_battle_id'], name='fk_capture_interception'),
        ForeignKeyConstraint(['world_id', 'coalition_mission_id', 'attacker_battle_id', 'defender_battle_id'],
            ['coalition_city_pairs.world_id', 'coalition_city_pairs.mission_id',
             'coalition_city_pairs.attacker_battle_id', 'coalition_city_pairs.defender_battle_id'], name='fk_capture_coalition_city'),
        ForeignKeyConstraint(['world_id', 'field_mission_id', 'attacker_battle_id', 'defender_battle_id'],
            ['field_pairs.world_id', 'field_pairs.mission_id', 'field_pairs.attacker_battle_id',
             'field_pairs.defender_battle_id'], name='fk_capture_field_pair'),
        CheckConstraint('num_nonnulls(mission_id,interception_mission_id,coalition_mission_id,field_mission_id)=1', name='capture_origin'),
        CheckConstraint('city_id<>captor_city_id AND account_id<>captor_account_id AND captured_us>=0 AND release_due_us>captured_us '
            'AND level BETWEEN 1 AND 50 AND ransom_quantity BETWEEN 1 AND 5000000000000 AND initial_units BETWEEN 1 AND 1000000 '
            'AND initial_hp_milli>0 AND lost_manpower>0 AND world_revision>=0', name='capture_bounds'),
        CheckConstraint('attacker_battle_id<>defender_battle_id AND '
            '((losing_battle_id=attacker_battle_id AND winning_battle_id=defender_battle_id) OR '
            '(losing_battle_id=defender_battle_id AND winning_battle_id=attacker_battle_id))', name='capture_encounter'),
        Index('ix_capture_owner', 'world_id', 'city_id', 'captured_us'),
        Index('ix_capture_captor', 'world_id', 'captor_city_id', 'captured_us'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    catalog_id: Mapped[str] = mapped_column(String(64))
    commander_id: Mapped[UUID]
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    captor_city_id: Mapped[UUID]
    captor_account_id: Mapped[UUID]
    mission_id: Mapped[UUID | None]
    interception_mission_id: Mapped[UUID | None]
    coalition_mission_id: Mapped[UUID | None]
    field_mission_id: Mapped[UUID | None]
    losing_battle_id: Mapped[UUID]
    winning_battle_id: Mapped[UUID]
    attacker_battle_id: Mapped[UUID]
    defender_battle_id: Mapped[UUID]
    captured_us: Mapped[int] = mapped_column(BigInteger)
    release_due_us: Mapped[int] = mapped_column(BigInteger)
    ransom_quantity: Mapped[int] = mapped_column(BigInteger)
    level: Mapped[int]
    initial_units: Mapped[int]
    initial_hp_milli: Mapped[int] = mapped_column(BigInteger)
    lost_manpower: Mapped[int]
    world_revision: Mapped[int] = mapped_column(BigInteger)


class CaptureResolution(Base):
    __tablename__ = 'commander_capture_resolutions'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'capture_id', 'city_id', 'account_id', 'captor_city_id', 'captor_account_id',
            'captured_us', 'release_due_us', 'ransom_quantity'],
            ['commander_captures.world_id', 'commander_captures.id', 'commander_captures.city_id',
             'commander_captures.account_id', 'commander_captures.captor_city_id', 'commander_captures.captor_account_id',
             'commander_captures.captured_us', 'commander_captures.release_due_us', 'commander_captures.ransom_quantity']),
        UniqueConstraint('world_id', 'actor_account_id', 'command_id', name='uq_capture_resolution_command'),
        CheckConstraint('captured_us<=resolved_us AND resolved_us<release_due_us AND world_revision>=0 AND '
            "((reason='ransom' AND actor_city_id=city_id AND actor_account_id=account_id AND paid_quantity=ransom_quantity) OR "
            "(reason='released' AND actor_city_id=captor_city_id AND actor_account_id=captor_account_id AND paid_quantity=0))",
            name='capture_resolution_bounds'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    capture_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    captor_city_id: Mapped[UUID]
    captor_account_id: Mapped[UUID]
    captured_us: Mapped[int] = mapped_column(BigInteger)
    release_due_us: Mapped[int] = mapped_column(BigInteger)
    ransom_quantity: Mapped[int] = mapped_column(BigInteger)
    actor_city_id: Mapped[UUID]
    actor_account_id: Mapped[UUID]
    command_id: Mapped[UUID]
    resolved_us: Mapped[int] = mapped_column(BigInteger)
    world_revision: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(String(16))
    paid_quantity: Mapped[int] = mapped_column(BigInteger)
