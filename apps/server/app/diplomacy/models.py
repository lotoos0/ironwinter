"""Append-only scoped pair states; an accepted war event also proves forfeiture."""
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class RelationEvent(Base):
    __tablename__ = 'relation_events'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'catalog_id'], ['worlds.id', 'worlds.catalog_id']),
        ForeignKeyConstraint(['world_id', 'first_city_id'], ['cities.world_id', 'cities.id']),
        ForeignKeyConstraint(['world_id', 'second_city_id'], ['cities.world_id', 'cities.id']),
        ForeignKeyConstraint(['world_id', 'actor_city_id', 'actor_account_id'],
            ['cities.world_id', 'cities.id', 'cities.account_id']),
        UniqueConstraint('world_id', 'first_city_id', 'second_city_id', 'pair_revision', name='uq_relation_pair_revision'),
        UniqueConstraint('world_id', 'world_revision', name='uq_relation_world_revision'),
        UniqueConstraint('world_id', 'id', 'actor_city_id', 'actor_account_id', name='uq_relation_event_actor'),
        UniqueConstraint('world_id', 'id', 'first_city_id', 'second_city_id', 'actor_city_id', 'actor_account_id',
            'catalog_id', 'issued_us', 'action', name='uq_relation_interception_scope'),
        CheckConstraint('first_city_id<second_city_id AND actor_city_id IN (first_city_id,second_city_id) '
            'AND pair_revision>0 AND world_revision>0 AND issued_us>=0', name='relation_identity'),
        CheckConstraint("relation IN ('neutral','hostile','war','non_aggression','trade_agreement','allied') "
            "AND action IN ('propose','accept','reject','withdraw','terminate','declare_war','hostile_dispatch')", name='relation_state'),
        CheckConstraint("((action='propose' AND proposal_id IS NOT NULL AND proposer_city_id=actor_city_id) "
            "OR (action<>'propose' AND proposal_id IS NULL)) AND (action<>'declare_war' OR relation='war') AND (action<>'hostile_dispatch' OR relation IN ('hostile','war'))",
            name='relation_action'),
        CheckConstraint('(proposal_id IS NULL AND proposer_city_id IS NULL AND proposed_relation IS NULL) OR '
            "(proposal_id IS NOT NULL AND proposer_city_id IS NOT NULL AND proposed_relation IS NOT NULL "
            "AND proposer_city_id IN (first_city_id,second_city_id) "
            "AND proposed_relation IN ('neutral','non_aggression','trade_agreement','allied'))", name='relation_proposal'),
        Index('ix_relation_pair', 'world_id', 'first_city_id', 'second_city_id', 'pair_revision'),
        Index('ix_relation_first', 'world_id', 'first_city_id', 'world_revision'),
        Index('ix_relation_second', 'world_id', 'second_city_id', 'world_revision'),
        Index('ix_relation_actor', 'world_id', 'actor_city_id', 'action', 'issued_us'),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    world_id: Mapped[UUID]
    catalog_id: Mapped[str] = mapped_column(String(64))
    first_city_id: Mapped[UUID]
    second_city_id: Mapped[UUID]
    actor_city_id: Mapped[UUID]
    actor_account_id: Mapped[UUID]
    relation: Mapped[str] = mapped_column(String(24))
    action: Mapped[str] = mapped_column(String(24))
    pair_revision: Mapped[int] = mapped_column(BigInteger)
    world_revision: Mapped[int] = mapped_column(BigInteger)
    issued_us: Mapped[int] = mapped_column(BigInteger)
    proposal_id: Mapped[UUID | None]
    proposer_city_id: Mapped[UUID | None]
    proposed_relation: Mapped[str | None] = mapped_column(String(24))
