"""World/generation-scoped boss effort and private physically collectible rewards."""
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.npc import models as camp_models  # noqa: F401 - standalone worker target registration


class BossContribution(Base):
    __tablename__ = "boss_contributions"
    __table_args__ = (
        ForeignKeyConstraint(["world_id","camp_id"],["npc_camps.world_id","npc_camps.id"]),
        ForeignKeyConstraint(["world_id","account_id"],["world_memberships.world_id","world_memberships.account_id"]),
        CheckConstraint("generation >= 0 AND damage_milli > 0",name="boss_contribution_bounds"),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    camp_id: Mapped[UUID] = mapped_column(primary_key=True)
    generation: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[UUID] = mapped_column(primary_key=True)
    damage_milli: Mapped[int] = mapped_column(BigInteger)


class BossReward(Base):
    __tablename__ = "boss_rewards"
    __table_args__ = (
        ForeignKeyConstraint(["world_id","camp_id","generation","account_id"],
            ["boss_contributions.world_id","boss_contributions.camp_id","boss_contributions.generation","boss_contributions.account_id"]),
        UniqueConstraint("world_id","id"),UniqueConstraint("world_id","camp_id","generation","account_id"),
        CheckConstraint("created_us >= 0 AND expires_us > created_us",name="boss_reward_time"),
        Index("ix_boss_rewards_owner","world_id","account_id","created_us","id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    camp_id: Mapped[UUID]
    generation: Mapped[int]
    account_id: Mapped[UUID]
    created_us: Mapped[int] = mapped_column(BigInteger)
    expires_us: Mapped[int] = mapped_column(BigInteger)
    original: Mapped[dict[str,int]] = mapped_column(JSONB)
    remaining: Mapped[dict[str,int]] = mapped_column(JSONB)
    algorithm: Mapped[str] = mapped_column(String(24),default="boss-share-1")
