import os
from datetime import UTC, datetime
from time import perf_counter
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy import and_, select, text

from app.cities.models import Ledger
from app.database import projection_slot
from app.season_clock import SeasonClock
from app import quests
from app import standings
from app.simulation.clock import game_time
from app.cities.service import world_clock
from app.cities.service import (
    cancel_construction, city_view, join_world, own_city, start_construction,
)
from app.models import Account, LoginSession
from app.economy.commands import RepairCommand, SurvivalCommand, configure_survival, start_repair
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.models import Membership, World, WorldClock, WorldSeason
from app.worlds.schemas import (
    CityView, Command, CommandResult, ConstructionCommand, JoinWorld,
    LedgerView, SeasonView, WorldView,
)
from app.worlds.service import execute_command, member, visible_world, world_view, world_catalog
from app.factions.rules import FactionRules

router = APIRouter(prefix="/api/v1/worlds", tags=["worlds and cities"])
Reader = Annotated[LoginSession, Depends(current_session)]
Commander = Annotated[LoginSession, Depends(command_session)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


@router.get("/season/medals")
def read_medals(db: DB, actor: Reader,
                offset: Annotated[int, Query(ge=0, le=10000)] = 0) -> list[standings.MedalView]:
    return standings.medals(db, actor.account_id, offset)


@router.get("/{world_id}/season/standings")
def read_standings(world_id: UUID, db: DB, actor: Reader, alliance: bool = False,
                   offset: Annotated[int, Query(ge=0, le=10000)] = 0) -> list[standings.Standing]:
    rate_limit(str(actor.account_id), namespace="season-standings", limit=30)
    return standings.standings(db, visible_world(db, world_id, actor.account_id, lock=True),
                               actor.account_id, alliance, offset)


@router.get("/{world_id}/quests")
def read_quests(world_id: UUID, db: DB, actor: Reader) -> list[quests.QuestView]:
    return quests.list_quests(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id)


@router.post("/{world_id}/quests/claim")
def claim_quest(world_id: UUID, body: quests.ClaimQuest, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["quest-claim", str(world_id), body.model_dump()],
                           lambda: quests.claim(db, visible_world(db, world_id, actor.account_id, lock=True),
                                                actor.account_id, body))


@router.get("/{world_id}/quests/history")
def quest_history(world_id: UUID, db: DB, actor: Reader,
                  offset: Annotated[int, Query(ge=0, le=10000)] = 0) -> list[quests.QuestAchievement]:
    return quests.history(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id, offset)


@router.get("/{world_id}/season")
def read_season(world_id: UUID, db: DB, actor: Reader) -> SeasonView | None:
    world = visible_world(db, world_id, actor.account_id, lock=False)
    member(db, world_id, actor.account_id)
    record = db.get(WorldSeason, world_id)
    if record is None:
        return None
    schedule = SeasonClock(record.start_us, record.days)
    at_us = game_time(world_clock(db, world), datetime.now(UTC))
    return SeasonView(start_us=record.start_us, end_us=schedule.window.end_us, days=record.days,
                      phase=schedule.phase(at_us), game_us=at_us, successor_id=record.successor_id,
                      archived=db.get(standings.FinalStandings, world_id) is not None)


@router.get("", response_model=list[WorldView])
def list_worlds(
    db: DB, actor: Reader, offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 50,
) -> list[WorldView]:
    account = db.get(Account, actor.account_id)
    rows = db.execute(select(World, Membership.account_id, WorldClock.speed).join(
        WorldClock, WorldClock.world_id == World.id).outerjoin(
        Membership, and_(Membership.world_id == World.id, Membership.account_id == actor.account_id),
    ).where(World.mode.in_(["public", "development"] if account and account.is_admin else ["public"]))
        .order_by(World.created_at.desc(), World.id).offset(offset).limit(limit))
    return [world_view(world, account_id is not None, speed) for world, account_id, speed in rows]


@router.get("/{world_id}/factions", response_model=dict[str, FactionRules])
def faction_profiles(world_id: UUID, db: DB, actor: Reader) -> dict[str, FactionRules]:
    return world_catalog(db, visible_world(db, world_id, actor.account_id, lock=False)).faction_rules


@router.post("/{world_id}/join", response_model=CommandResult)
def join(world_id: UUID, body: JoinWorld, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["join", str(world_id), body.model_dump()],
                            lambda: join_world(db, visible_world(db, world_id, actor.account_id,
                                                                 lock=True), actor.account_id, body))


@router.get("/{world_id}/city", response_model=CityView, dependencies=[Depends(projection_slot, scope="function")])
def overview(world_id: UUID, db: DB, request: Request) -> CityView:
    # Begin before authentication so every query observes one committed revision.
    db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    actor = current_session(request, db)
    world = visible_world(db, world_id, actor.account_id, lock=False)
    catalog = world_catalog(db, world)
    if catalog.survival is None:
        # Legacy reads settle jobs. Recheck access and catalog under the original
        # write lock, including worlds upgraded between the two transactions.
        db.rollback()
        actor = current_session(request, db)
        world = visible_world(db, world_id, actor.account_id, lock=True)
        catalog = world_catalog(db, world)
    return city_view(db, world, actor.account_id, catalog)


@router.post("/{world_id}/city/construction", response_model=CommandResult)
def construct(
    world_id: UUID, body: ConstructionCommand, db: DB, actor: Commander, key: Key, response: Response,
) -> CommandResult:
    marks: list[float] = []

    def build() -> CommandResult:
        if os.getenv("IRONWINTER_CONSTRUCTION_TIMING") == "1":
            marks.append(perf_counter())
        world = visible_world(db, world_id, actor.account_id, lock=True)
        if marks:
            marks.append(perf_counter())
        result = start_construction(db, world, actor.account_id, body)
        if marks:
            marks.append(perf_counter())
        return result

    result = execute_command(db, actor.account_id, key, ["build", str(world_id), body.model_dump()], build)
    if marks:  # A receipt replay does not run the action.
        started, acquired, reserved = marks
        response.headers["Server-Timing"] = (
            f"world;dur={(acquired - started) * 1000:.3f}, "
            f"build;dur={(reserved - acquired) * 1000:.3f}, "
            f"receipt;dur={(perf_counter() - reserved) * 1000:.3f}"
        )
    return result


@router.post("/{world_id}/city/survival", response_model=CommandResult)
def survival(world_id: UUID, body: SurvivalCommand, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["survival", str(world_id), body.model_dump()],
                            lambda: configure_survival(db, visible_world(
                                db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post("/{world_id}/city/repair", response_model=CommandResult)
def repair(world_id: UUID, body: RepairCommand, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["repair", str(world_id), body.model_dump()],
                            lambda: start_repair(db, visible_world(
                                db, world_id, actor.account_id, lock=True), actor.account_id, body))


@router.post("/{world_id}/jobs/{job_id}/cancel", response_model=CommandResult)
def cancel(
    world_id: UUID, job_id: UUID, body: Command, db: DB, actor: Commander, key: Key,
) -> CommandResult:
    return execute_command(db, actor.account_id, key,
                            ["cancel", str(world_id), str(job_id), body.model_dump()],
                            lambda: cancel_construction(db, visible_world(
                                db, world_id, actor.account_id, lock=True), actor.account_id,
                                job_id, body.expected_revision))


@router.get("/{world_id}/city/ledger", response_model=list[LedgerView])
def ledger(
    world_id: UUID, db: DB, actor: Reader,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[LedgerView]:
    visible_world(db, world_id, actor.account_id, lock=False)
    city = own_city(db, world_id, actor.account_id)
    entries = db.scalars(select(Ledger).where(Ledger.world_id == world_id, Ledger.city_id == city.id)
                         .order_by(Ledger.game_us.desc(), Ledger.id).offset(offset).limit(limit))
    return [LedgerView(id=e.id, resource=e.resource, delta=e.delta, reason=e.reason,
                        game_us=e.game_us, correlation_id=e.correlation_id) for e in entries]
