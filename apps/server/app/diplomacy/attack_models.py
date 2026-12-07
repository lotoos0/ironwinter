"""Frozen hostile dispatch and once-only owned city-battle resolution."""
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class CityAttack(Base):
    __tablename__ = 'city_attacks'
    __table_args__ = (
        UniqueConstraint('world_id', 'mission_id', 'attacker_battle_id', 'defender_battle_id', name='uq_city_attack_battles'),
        ForeignKeyConstraint(['world_id', 'mission_id', 'city_id', 'account_id', 'mission_kind'],
            ['missions.world_id', 'missions.id', 'missions.city_id', 'missions.account_id', 'missions.kind']),
        ForeignKeyConstraint(['world_id', 'target_city_id', 'target_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'relation_event_id', 'city_id', 'account_id'],
            ['relation_events.world_id', 'relation_events.id', 'relation_events.actor_city_id', 'relation_events.actor_account_id']),
        ForeignKeyConstraint(['world_id', 'attacker_battle_id', 'city_id', 'account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        ForeignKeyConstraint(['world_id', 'defender_battle_id', 'target_city_id', 'target_account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        CheckConstraint("mission_kind='city_attack' AND city_id<>target_city_id AND account_id<>target_account_id AND issued_us>=0",
            name='city_attack_identity'),
        CheckConstraint("(settled_us IS NULL AND outcome IS NULL AND attacker_battle_id IS NULL AND defender_battle_id IS NULL) OR "
            "(settled_us IS NOT NULL AND outcome IS NOT NULL AND settled_us>=issued_us AND ((outcome='battle' AND attacker_battle_id IS NOT NULL AND defender_battle_id IS NOT NULL "
            "AND attacker_battle_id<>defender_battle_id) OR (outcome IN ('blocked','recalled','lost') "
            "AND attacker_battle_id IS NULL AND defender_battle_id IS NULL)))", name='city_attack_resolution'),
        Index('ix_city_attack_owner', 'world_id', 'city_id', 'issued_us'),
        Index('ix_city_attack_target', 'world_id', 'target_city_id', 'issued_us'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    target_city_id: Mapped[UUID]
    target_account_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    mission_kind: Mapped[str] = mapped_column(String(24), default='city_attack', server_default='city_attack')
    relation_event_id: Mapped[UUID]
    issued_us: Mapped[int] = mapped_column(BigInteger)
    settled_us: Mapped[int | None] = mapped_column(BigInteger)
    outcome: Mapped[str | None] = mapped_column(String(24))
    attacker_battle_id: Mapped[UUID | None]
    defender_battle_id: Mapped[UUID | None]
