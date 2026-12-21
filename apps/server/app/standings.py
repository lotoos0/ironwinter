"""World-local Dominion standings derived from durable gameplay records."""
from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy import distinct, exists, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.cities.models import City, Ledger
from app.cities.service import world_clock
from app.database import Base
from app.diplomacy.alliance_models import Alliance, AllianceEvent, AllianceMember
from app.exploration.missions import Mission
from app.outposts.models import Outpost
from app.quests import schedule
from app.season_clock import DAY_US, Window
from app.simulation.clock import game_time
from app.simulation.models import Job
from app.worlds.models import World
from app.worlds.service import member, world_catalog


class Dominion(BaseModel):
    territory: int = 0
    holdings: int = 0
    military: int = 0
    economy: int = 0
    research: int = 0

    def total(self) -> int:
        return self.territory + self.holdings + self.military + self.economy + self.research


class Standing(BaseModel):
    id: UUID
    name: str
    rank: int
    score: int
    breakdown: Dominion


class FinalStandings(Base):
    __tablename__ = 'final_standings'
    __table_args__ = (CheckConstraint('ended_us > 0'),)
    world_id: Mapped[UUID] = mapped_column(ForeignKey('world_seasons.world_id'), primary_key=True)
    ended_us: Mapped[int] = mapped_column(BigInteger)
    cities: Mapped[list[dict[str, object]]] = mapped_column(JSONB)
    alliances: Mapped[list[dict[str, object]]] = mapped_column(JSONB)


class SeasonMedal(Base):
    __tablename__ = 'season_medals'
    __table_args__ = (
        ForeignKeyConstraint(['world_id', 'city_id', 'account_id'], ['cities.world_id', 'cities.id', 'cities.account_id']),
        UniqueConstraint('world_id', 'place', name='uq_season_medal_place'),
        CheckConstraint('place BETWEEN 1 AND 3'),
    )
    world_id: Mapped[UUID] = mapped_column(ForeignKey('final_standings.world_id'), primary_key=True)
    city_id: Mapped[UUID]
    account_id: Mapped[UUID] = mapped_column(primary_key=True, index=True)
    place: Mapped[int]


class MedalView(BaseModel):
    world_id: UUID
    world_name: str
    ended_us: int
    place: int


def medals(db: Session, actor: UUID, offset: int) -> list[MedalView]:
    # Development awards stay in the operator's test collection.
    from app.models import Account
    account = db.get(Account, actor)
    allowed_modes = ('public', 'development') if account and account.is_admin else ('public',)
    rows = db.execute(select(SeasonMedal, World.name, FinalStandings.ended_us)
        .join(World, World.id == SeasonMedal.world_id)
        .join(FinalStandings, FinalStandings.world_id == SeasonMedal.world_id)
        .where(SeasonMedal.account_id == actor, World.mode.in_(allowed_modes))
        .order_by(World.created_at.desc(), World.id).offset(offset).limit(25))
    return [MedalView(world_id=medal.world_id, world_name=name, ended_us=ended, place=medal.place)
            for medal, name, ended in rows]


def weighted(score: Dominion) -> Dominion:
    """Scale capped city progress to 10,000 points before alliance aggregation."""
    return Dominion(territory=30 * score.territory, holdings=25 * score.holdings,
                    military=20 * score.military, economy=15 * score.economy,
                    research=10 * score.research)


def points(db: Session, world: World, window: Window, at_us: int) -> dict[UUID, Dominion]:
    wid = world.id
    result: dict[UUID, Dominion] = {}
    jobs = db.execute(select(Job.city_id, Job.kind, func.count()).where(
        Job.world_id == wid, Job.status == 'completed', Job.kind.in_(['construction', 'research']),
        Job.due_us >= window.start_us, Job.due_us < window.end_us, Job.due_us <= at_us,
    ).group_by(Job.city_id, Job.kind))
    for city, kind, count in jobs:
        score = result.setdefault(city, Dominion())
        if kind == 'research':
            score.research = min(100, 5 * count)
        else:
            score.economy = min(100, 2 * count)
    victories = db.execute(select(Mission.city_id, func.count(distinct(Mission.camp_id))).where(
        Mission.world_id == wid, Mission.kind == 'expedition', Mission.status == 'completed',
        Mission.outcome == 'victory', Mission.settled_us >= window.start_us,
        Mission.settled_us < window.end_us, Mission.settled_us <= at_us,
    ).group_by(Mission.city_id))
    for city, count in victories:
        result.setdefault(city, Dominion()).military = min(100, 10 * count)
    posts = db.execute(select(Outpost.city_id, Outpost.created_us, Outpost.deposit).where(
        Outpost.world_id == wid, Outpost.created_us >= window.start_us,
        Outpost.created_us < window.end_us, Outpost.created_us <= at_us))
    for city, created, deposit in posts:
        score = result.setdefault(city, Dominion())
        score.territory = min(100, score.territory + 10)
        if deposit is not None:
            score.holdings = min(100, score.holdings + (at_us - created) // DAY_US)
    if world_catalog(db, world).version == 'multiplayer-1':
        return {city: weighted(score) for city, score in result.items()}
    return result


def rank(rows: list[tuple[UUID, str, Dominion]], offset: int = 0, limit: int | None = 25) -> list[Standing]:
    rows.sort(key=lambda row: (-row[2].total(), row[0]))
    return [Standing(id=identifier, name=name, rank=offset + index, score=score.total(), breakdown=score)
            for index, (identifier, name, score) in enumerate(
                rows[offset:offset + limit if limit is not None else None], start=1)]


def city_rows(db: Session, wid: UUID, scores: dict[UUID, Dominion],
              *, before_us: int | None = None) -> list[tuple[UUID, str, Dominion]]:
    query = select(City.id, City.name).where(City.world_id == wid)
    if before_us is not None:
        query = query.where(exists().where(Ledger.world_id == wid, Ledger.city_id == City.id,
                                         Ledger.reason == 'starter_grant', Ledger.game_us < before_us))
    return [(cid, name, scores.get(cid, Dominion())) for cid, name in db.execute(query)]


def alliance_rows(db: Session, wid: UUID, scores: dict[UUID, Dominion],
                  *, before_us: int | None = None) -> list[tuple[UUID, str, Dominion]]:
    totals: dict[UUID, tuple[str, Dominion]] = {}
    if before_us is None:
        members = db.execute(select(Alliance.id, Alliance.name, AllianceMember.city_id).join(
            AllianceMember, (Alliance.world_id == AllianceMember.world_id) & (Alliance.id == AllianceMember.alliance_id),
        ).where(Alliance.world_id == wid, ~Alliance.disbanded))
        for aid, name, cid in members:
            add_member(totals, scores, aid, name, cid)
    else:
        roster: dict[UUID, set[UUID]] = {}
        events = db.scalars(select(AllianceEvent).where(AllianceEvent.world_id == wid,
            AllianceEvent.issued_us < before_us).order_by(AllianceEvent.alliance_id, AllianceEvent.revision))
        for event in events:
            members_at_end = roster.setdefault(event.alliance_id, set())
            if event.action in ('create', 'accept'):
                members_at_end.add(event.actor_id)
            elif event.action == 'leave':
                members_at_end.discard(event.actor_id)
            elif event.action == 'remove' and event.target_id is not None:
                members_at_end.discard(event.target_id)
            elif event.action == 'disband':
                members_at_end.clear()
        for aid, name in db.execute(select(Alliance.id, Alliance.name).where(Alliance.world_id == wid)):
            for cid in roster.get(aid, set()):
                add_member(totals, scores, aid, name, cid)
    return [(aid, name, total) for aid, (name, total) in totals.items()]


def add_member(totals: dict[UUID, tuple[str, Dominion]], scores: dict[UUID, Dominion],
               aid: UUID, name: str, cid: UUID) -> None:
    _, total = totals.setdefault(aid, (name, Dominion()))
    score = scores.get(cid, Dominion())
    total.territory += score.territory
    total.holdings += score.holdings
    total.military += score.military
    total.economy += score.economy
    total.research += score.research


def archive(db: Session, world: World, window: Window) -> None:
    """Caller owns the world lock and has settled due work through the cutoff."""
    scores = points(db, world, window, window.end_us)
    cities = rank(city_rows(db, world.id, scores, before_us=window.end_us), limit=None)
    alliances = rank(alliance_rows(db, world.id, scores, before_us=window.end_us), limit=None)
    db.add(FinalStandings(world_id=world.id, ended_us=window.end_us,
                         cities=[row.model_dump(mode='json') for row in cities],
                         alliances=[row.model_dump(mode='json') for row in alliances]))
    db.flush()
    for row in cities[:3]:
        if row.score > 0:
            city = db.get_one(City, row.id)
            db.add(SeasonMedal(world_id=world.id, city_id=city.id, account_id=city.account_id, place=row.rank))


def standings(db: Session, world: World, actor: UUID, alliance: bool, offset: int) -> list[Standing]:
    member(db, world.id, actor)
    season = schedule(db, world)
    at_us = game_time(world_clock(db, world), datetime.now(UTC))
    if season is None or not season.window.contains(at_us):
        final = db.get(FinalStandings, world.id) if season else None
        rows = (final.alliances if alliance else final.cities) if final else []
        return [Standing.model_validate(row) for row in rows[offset:offset + 25]]
    scores = points(db, world, season.window, at_us)
    if not alliance:
        return rank(city_rows(db, world.id, scores), offset)
    return rank(alliance_rows(db, world.id, scores), offset)
