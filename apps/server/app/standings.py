"""World-local Dominion standings derived from durable gameplay records."""
from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import world_clock
from app.diplomacy.alliance_models import Alliance, AllianceMember
from app.exploration.missions import Mission
from app.outposts.models import Outpost
from app.quests import schedule
from app.season_clock import DAY_US, Window
from app.simulation.clock import game_time
from app.simulation.models import Job
from app.worlds.models import World
from app.worlds.service import member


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


def points(db: Session, wid: UUID, window: Window, at_us: int) -> dict[UUID, Dominion]:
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
    return result


def rank(rows: list[tuple[UUID, str, Dominion]], offset: int) -> list[Standing]:
    rows.sort(key=lambda row: (-row[2].total(), row[0]))
    return [Standing(id=identifier, name=name, rank=offset + index, score=score.total(), breakdown=score)
            for index, (identifier, name, score) in enumerate(rows[offset:offset + 25], start=1)]


def standings(db: Session, world: World, actor: UUID, alliance: bool, offset: int) -> list[Standing]:
    member(db, world.id, actor)
    season = schedule(db, world)
    at_us = game_time(world_clock(db, world), datetime.now(UTC))
    if season is None or not season.window.contains(at_us):
        return []
    scores = points(db, world.id, season.window, at_us)
    if not alliance:
        return rank([(cid, name, scores.get(cid, Dominion())) for cid, name in db.execute(
            select(City.id, City.name).where(City.world_id == world.id))], offset)
    totals: dict[UUID, tuple[str, Dominion]] = {}
    members = db.execute(select(Alliance.id, Alliance.name, AllianceMember.city_id).join(
        AllianceMember, (Alliance.world_id == AllianceMember.world_id) & (Alliance.id == AllianceMember.alliance_id),
    ).where(Alliance.world_id == world.id, ~Alliance.disbanded))
    for aid, name, cid in members:
        _, total = totals.setdefault(aid, (name, Dominion()))
        score = scores.get(cid, Dominion())
        total.territory += score.territory
        total.holdings += score.holdings
        total.military += score.military
        total.economy += score.economy
        total.research += score.research
    return rank([(aid, name, total) for aid, (name, total) in totals.items()], offset)
