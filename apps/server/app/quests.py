"""Development season quests based on completed, world-owned gameplay."""
from datetime import UTC, datetime
from typing import Literal, cast
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.cities.models import City
from app.cities.service import own_city, world_clock
from app.content import Catalog
from app.database import Base
from app.exploration.missions import Mission
from app.combat.models import Battle
from app.npc.raids import Raid
from app.outposts.models import Outpost
from app.season_clock import Cadence, DAY_US, SeasonClock, Window
from app.simulation.clock import game_time
from app.simulation.models import Job
from app.worlds.models import World, WorldSeason
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, world_catalog

Quest = Literal['build', 'recruit', 'research', 'expedition', 'hold_deposit', 'repel_raid']
QUESTS: dict[Quest, Cadence] = {
    'build': 'tutorial', 'recruit': 'daily', 'research': 'weekly', 'expedition': 'seasonal',
    'hold_deposit': 'resource_wars',
    'repel_raid': 'final_winter',
}


def available_quests(catalog: Catalog) -> set[Quest]:
    available: set[Quest] = {'build'}
    if catalog.military is not None:
        available.add('recruit')
    if catalog.research is not None:
        available.add('research')
    if catalog.npc is not None:
        available.add('expedition')
        if catalog.npc.raids is not None:
            available.add('repel_raid')
    if catalog.outposts is not None:
        available.add('hold_deposit')
    return available


class QuestClaim(Base):
    __tablename__ = 'quest_claims'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'city_id'], ['cities.world_id', 'cities.id']),
        ForeignKeyConstraint(['world_id'], ['world_seasons.world_id']),
        CheckConstraint("quest IN ('build','recruit','research','expedition','hold_deposit','repel_raid')", name='quest_type'),
        CheckConstraint('period_start_us >= 0 AND claimed_us >= period_start_us'),
    )
    world_id: Mapped[UUID] = mapped_column(primary_key=True)
    city_id: Mapped[UUID] = mapped_column(primary_key=True)
    quest: Mapped[str] = mapped_column(String(16), primary_key=True)
    period_start_us: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    claimed_us: Mapped[int] = mapped_column(BigInteger)
    evidence_id: Mapped[UUID]


class ClaimQuest(Command):
    quest: Quest
    period_start_us: int = Field(strict=True, ge=0)


class QuestView(BaseModel):
    quest: Quest
    cadence: Cadence
    period_start_us: int
    period_end_us: int
    completed: bool
    claimed: bool


class QuestAchievement(BaseModel):
    quest: Quest
    period_start_us: int
    claimed_us: int


def history(db: Session, world: World, actor: UUID, offset: int) -> list[QuestAchievement]:
    city = own_city(db, world.id, actor)
    rows = db.scalars(select(QuestClaim).where(QuestClaim.world_id == world.id, QuestClaim.city_id == city.id)
                      .order_by(QuestClaim.claimed_us.desc(), QuestClaim.quest, QuestClaim.period_start_us)
                      .offset(offset).limit(25))
    return [QuestAchievement(quest=cast(Quest, row.quest), period_start_us=row.period_start_us,
                             claimed_us=row.claimed_us) for row in rows]


def evidence(db: Session, city: City, quest: Quest, window: Window, at_us: int) -> UUID | None:
    if quest == 'repel_raid':
        return db.scalar(select(Raid.id).join(Battle, (Battle.world_id == Raid.world_id)
            & (Battle.id == Raid.battle_id)).where(
            Raid.world_id == city.world_id, Raid.city_id == city.id, Raid.outcome.in_(['held', 'raiders_defeated']),
            Battle.city_id == city.id, Battle.kind == 'raid', Battle.game_us >= window.start_us,
            Battle.game_us < window.end_us, Battle.game_us <= at_us,
        ).order_by(Battle.game_us, Raid.id).limit(1))
    if quest == 'hold_deposit':
        if at_us - window.start_us < DAY_US:
            return None
        return db.scalar(select(Outpost.id).where(
            Outpost.world_id == city.world_id, Outpost.city_id == city.id, Outpost.deposit.is_not(None),
            Outpost.created_us <= at_us - DAY_US,
        ).order_by(Outpost.created_us, Outpost.id).limit(1))
    if quest == 'expedition':
        return db.scalar(select(Mission.id).where(
            Mission.world_id == city.world_id, Mission.city_id == city.id,
            Mission.kind == 'expedition', Mission.status == 'completed', Mission.outcome == 'victory',
            Mission.settled_us >= window.start_us, Mission.settled_us < window.end_us,
            Mission.settled_us <= at_us,
        ).order_by(Mission.settled_us, Mission.id).limit(1))
    kind = {'build': 'construction', 'recruit': 'recruitment', 'research': 'research'}[quest]
    return db.scalar(select(Job.id).where(
        Job.world_id == city.world_id, Job.city_id == city.id, Job.kind == kind,
        Job.status == 'completed', Job.due_us >= window.start_us, Job.due_us < window.end_us,
        Job.due_us <= at_us,
    ).order_by(Job.due_us, Job.id).limit(1))


def schedule(db: Session, world: World) -> SeasonClock | None:
    row = db.get(WorldSeason, world.id)
    return SeasonClock(row.start_us, row.days) if row is not None else None


def list_quests(db: Session, world: World, actor: UUID) -> list[QuestView]:
    city = own_city(db, world.id, actor)
    season = schedule(db, world)
    if season is None:
        return []
    available = available_quests(world_catalog(db, world))
    at_us = game_time(world_clock(db, world), datetime.now(UTC))
    result = []
    for quest, cadence in QUESTS.items():
        window = season.quest_window(cadence, at_us)
        if quest not in available or window is None:
            continue
        claimed = db.get(QuestClaim, (world.id, city.id, quest, window.start_us)) is not None
        result.append(QuestView(quest=quest, cadence=cadence, period_start_us=window.start_us,
                               period_end_us=window.end_us, claimed=claimed,
                               completed=claimed or evidence(db, city, quest, window, at_us) is not None))
    return result


def claim(db: Session, world: World, actor: UUID, body: ClaimQuest) -> CommandResult:
    city = own_city(db, world.id, actor)
    season = schedule(db, world)
    clock = world_clock(db, world)
    if body.expected_revision is not None and body.expected_revision != clock.revision:
        raise HTTPException(409, 'revision_conflict')
    now = datetime.now(UTC)
    at_us = game_time(clock, now)
    window = season.quest_window(QUESTS[body.quest], at_us) if season else None
    if window is None or body.period_start_us != window.start_us:
        raise HTTPException(409, 'quest_period_ended')
    if body.quest not in available_quests(world_catalog(db, world)):
        raise HTTPException(409, 'quest_unavailable')
    if db.get(QuestClaim, (world.id, city.id, body.quest, window.start_us)) is not None:
        raise HTTPException(409, 'quest_already_claimed')
    earned = evidence(db, city, body.quest, window, at_us)
    if earned is None:
        raise HTTPException(409, 'quest_incomplete')
    db.add(QuestClaim(world_id=world.id, city_id=city.id, quest=body.quest,
                      period_start_us=window.start_us, claimed_us=at_us, evidence_id=earned))
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
                         result={'quest': body.quest, 'period_start_us': window.start_us, 'claimed_us': at_us})
