"""Immutable owned field encounter evidence, separate from city attack history."""
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class InterceptionBattle(Base):
    __tablename__ = 'interception_battles'
    __table_args__ = (
        Index('ix_interception_battle_target', 'world_id', 'target_city_id', 'settled_us'),
        ForeignKeyConstraint(['world_id', 'mission_id'],
            ['interception_orders.world_id', 'interception_orders.mission_id']),
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'attacker_battle_id', 'city_id', 'account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        ForeignKeyConstraint(['world_id', 'defender_battle_id', 'target_city_id', 'target_account_id'],
            ['battles.world_id', 'battles.id', 'battles.city_id', 'battles.account_id']),
        UniqueConstraint('world_id', 'mission_id', 'attacker_battle_id', 'defender_battle_id', name='uq_interception_battles'),
        CheckConstraint('settled_us>=0 AND world_revision>=0 AND city_id<>target_city_id AND account_id<>target_account_id '
            "AND attacker_battle_id<>defender_battle_id AND jsonb_typeof(loot)='object'", name='interception_battle_bounds'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    catalog_id: Mapped[str] = mapped_column(String(64))
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    target_city_id: Mapped[UUID]
    target_account_id: Mapped[UUID]
    settled_us: Mapped[int] = mapped_column(BigInteger)
    world_revision: Mapped[int] = mapped_column(BigInteger)
    attacker_battle_id: Mapped[UUID]
    defender_battle_id: Mapped[UUID]
    loot: Mapped[dict[str, int]] = mapped_column(JSONB)

    @property
    def outcome(self) -> str:
        return 'battle'
