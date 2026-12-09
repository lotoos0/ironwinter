"""Append-only accepted interception facts; mutable patrol/results are separate."""
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.diplomacy.interception import Anchor


class InterceptionOrder(Base):
    __tablename__ = 'interception_orders'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'mission_id', 'city_id', 'account_id', 'army_id', 'catalog_id',
            'mission_kind', 'issued_us', 'plan_hash'], ['missions.world_id', 'missions.id', 'missions.city_id',
            'missions.account_id', 'missions.army_id', 'missions.catalog_id', 'missions.kind', 'missions.started_us', 'missions.plan_hash']),
        ForeignKeyConstraint(['world_id', 'target_mission_id', 'target_city_id', 'target_account_id', 'target_army_id',
            'catalog_id', 'target_kind', 'target_started_us', 'target_plan_hash'], ['missions.world_id', 'missions.id',
            'missions.city_id', 'missions.account_id', 'missions.army_id', 'missions.catalog_id', 'missions.kind',
            'missions.started_us', 'missions.plan_hash']),
        ForeignKeyConstraint(['world_id', 'relation_event_id', 'first_city_id', 'second_city_id', 'city_id', 'account_id',
            'catalog_id', 'issued_us', 'relation_action'], ['relation_events.world_id', 'relation_events.id',
            'relation_events.first_city_id', 'relation_events.second_city_id', 'relation_events.actor_city_id',
            'relation_events.actor_account_id', 'relation_events.catalog_id', 'relation_events.issued_us', 'relation_events.action']),
        UniqueConstraint('world_id', 'relation_event_id', name='uq_interception_dispatch_event'),
        CheckConstraint("mission_kind='intercept' AND relation_action='hostile_dispatch' AND mission_id<>target_mission_id "
            'AND city_id<>target_city_id AND account_id<>target_account_id AND army_id<>target_army_id '
            'AND first_city_id<second_city_id AND city_id IN (first_city_id,second_city_id) '
            'AND target_city_id IN (first_city_id,second_city_id)', name='interception_identity'),
        CheckConstraint('issued_us>=0 AND target_started_us>=0 AND target_started_us<=target_settled_us '
            'AND target_settled_us<=issued_us AND issued_us<target_due_us AND target_step>=0 '
            'AND patrol_seconds BETWEEN 0 AND 86400', name='interception_time'),
        CheckConstraint('x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255 '
            'AND observed_x BETWEEN 0 AND 255 AND observed_y BETWEEN 0 AND 255', name='interception_points'),
        Index('ix_interception_owner', 'world_id', 'city_id', 'issued_us'),
        Index('ix_interception_target', 'world_id', 'target_mission_id', 'issued_us'),
        Index('ix_interception_point', 'world_id', 'x', 'y'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    army_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    mission_kind: Mapped[str] = mapped_column(String(16), default='intercept', server_default='intercept')
    plan_hash: Mapped[str] = mapped_column(String(64))
    target_mission_id: Mapped[UUID]
    target_city_id: Mapped[UUID]
    target_account_id: Mapped[UUID]
    target_army_id: Mapped[UUID]
    target_kind: Mapped[str] = mapped_column(String(16))
    target_started_us: Mapped[int] = mapped_column(BigInteger)
    target_plan_hash: Mapped[str] = mapped_column(String(64))
    relation_event_id: Mapped[UUID]
    first_city_id: Mapped[UUID]
    second_city_id: Mapped[UUID]
    relation_action: Mapped[str] = mapped_column(String(24), default='hostile_dispatch', server_default='hostile_dispatch')
    issued_us: Mapped[int] = mapped_column(BigInteger)
    target_settled_us: Mapped[int] = mapped_column(BigInteger)
    target_due_us: Mapped[int] = mapped_column(BigInteger)
    target_step: Mapped[int]
    observed_x: Mapped[int]
    observed_y: Mapped[int]
    x: Mapped[int]
    y: Mapped[int]
    patrol_seconds: Mapped[int]

    def anchor(self) -> Anchor:
        return Anchor(self.world_id, self.city_id, self.account_id, self.army_id, self.target_city_id,
            self.target_account_id, self.target_army_id, self.target_mission_id, (self.x, self.y), self.issued_us)
