"""Scoped physical courier orders and once-only field handover receipts."""
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.diplomacy import reinforcement_models  # noqa: F401


class SupplyDelivery(Base):
    __tablename__ = 'supply_deliveries'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'mission_id', 'city_id', 'account_id', 'courier_kind'],
            ['missions.world_id', 'missions.id', 'missions.city_id', 'missions.account_id', 'missions.kind']),
        ForeignKeyConstraint(['world_id', 'recipient_id', 'recipient_city_id', 'recipient_account_id', 'recipient_kind'],
            ['missions.world_id', 'missions.id', 'missions.city_id', 'missions.account_id', 'missions.kind']),
        ForeignKeyConstraint(['world_id', 'recipient_id', 'patrol_arrived_us', 'patrol_expires_us'],
            ['interception_patrols.world_id', 'interception_patrols.mission_id',
             'interception_patrols.arrived_us', 'interception_patrols.expires_us'], name='fk_supply_patrol_window'),
        ForeignKeyConstraint(['world_id', 'recipient_id', 'reinforcement_arrived_us', 'reinforcement_expires_us'],
            ['reinforcement_stations.world_id', 'reinforcement_stations.mission_id',
             'reinforcement_stations.arrived_us', 'reinforcement_stations.expires_us'], name='fk_supply_reinforcement_window'),
        CheckConstraint("((recipient_phase='moving' AND patrol_arrived_us IS NULL AND patrol_expires_us IS NULL) OR "
            "(recipient_phase='patrol' AND recipient_kind='intercept' AND patrol_arrived_us IS NOT NULL "
            'AND patrol_expires_us IS NOT NULL AND 0<=patrol_arrived_us '
            'AND patrol_arrived_us<=meeting_us AND meeting_us<patrol_expires_us)) '
            'AND reinforcement_arrived_us IS NULL AND reinforcement_expires_us IS NULL OR '
            "(recipient_phase='reinforcement' AND recipient_kind='reinforce' "
            'AND patrol_arrived_us IS NULL AND patrol_expires_us IS NULL '
            'AND reinforcement_arrived_us IS NOT NULL AND reinforcement_expires_us IS NOT NULL '
            'AND 0<=reinforcement_arrived_us AND reinforcement_arrived_us<=meeting_us '
            'AND meeting_us<reinforcement_expires_us)', name='supply_recipient_phase'),
        ForeignKeyConstraint(['world_id', 'permission_id', 'recipient_id', 'city_id'],
            ['supply_permits.world_id', 'supply_permits.id', 'supply_permits.recipient_id', 'supply_permits.beneficiary_city_id'],
            name='fk_supply_permission_target'),
        CheckConstraint('(city_id=recipient_city_id AND permission_id IS NULL) OR '
            '(city_id<>recipient_city_id AND permission_id IS NOT NULL)', name='supply_permission_required'),
        CheckConstraint("courier_kind='field_supply' AND recipient_kind<>'field_supply' AND mission_id<>recipient_id",
            name='supply_distinct_missions'),
        CheckConstraint('meeting_us>0 AND recipient_step>=0 AND x BETWEEN 0 AND 255 AND y BETWEEN 0 AND 255',
            name='supply_meeting'),
        CheckConstraint("jsonb_typeof(goods)='object' AND jsonb_typeof(accepted)='object'", name='supply_quantities'),
        CheckConstraint("(outcome='pending' AND settled_us IS NULL AND accepted='{}'::jsonb) OR "
            "(outcome IN ('delivered','full','missed','recalled','lost') AND settled_us IS NOT NULL AND settled_us>=0)",
            name='supply_lifecycle'),
        Index('ix_supply_owner', 'world_id', 'account_id', 'meeting_us', 'mission_id'),
        Index('ix_supply_recipient', 'world_id', 'recipient_id', 'meeting_us'),
    )
    mission_id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    city_id: Mapped[UUID]
    account_id: Mapped[UUID]
    courier_kind: Mapped[str] = mapped_column(String(16), default='field_supply')
    recipient_id: Mapped[UUID]
    permission_id: Mapped[UUID | None]
    recipient_city_id: Mapped[UUID]
    recipient_account_id: Mapped[UUID]
    recipient_kind: Mapped[str] = mapped_column(String(16))
    recipient_phase: Mapped[str] = mapped_column(String(16), default='moving', server_default='moving')
    patrol_arrived_us: Mapped[int | None] = mapped_column(BigInteger)
    patrol_expires_us: Mapped[int | None] = mapped_column(BigInteger)
    reinforcement_arrived_us: Mapped[int | None] = mapped_column(BigInteger)
    reinforcement_expires_us: Mapped[int | None] = mapped_column(BigInteger)
    recipient_step: Mapped[int]
    recipient_plan_hash: Mapped[str] = mapped_column(String(64))
    x: Mapped[int]
    y: Mapped[int]
    meeting_us: Mapped[int] = mapped_column(BigInteger)
    goods: Mapped[dict[str, int]] = mapped_column(JSONB)
    accepted: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict)
    outcome: Mapped[str] = mapped_column(String(16), default='pending')
    settled_us: Mapped[int | None] = mapped_column(BigInteger)
