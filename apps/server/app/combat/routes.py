from typing import Annotated, Union
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import and_, func, select

from app.admin.service import require_admin
from app.combat.models import Battle, BattleRound
from app.combat.schemas import BattleDetail, BattleSummary, CoalitionBattleDetail, ReplayView, SkirmishCommand
from app.combat.service import detail, own_battle, replay, skirmish, summary
from app.models import LoginSession
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.schemas import CommandResult
from app.worlds.service import execute_command, visible_world

router = APIRouter(tags=["battle reports"])
Reader = Annotated[LoginSession, Depends(current_session)]
Commander = Annotated[LoginSession, Depends(command_session)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


@router.post("/api/v1/admin/worlds/{world_id}/skirmish", response_model=CommandResult)
def scenario(world_id: UUID, body: SkirmishCommand, db: DB, actor: Commander, key: Key) -> CommandResult:
    require_admin(db, actor.account_id)
    return execute_command(db, actor.account_id, key, ["development_skirmish", str(world_id), body.model_dump(mode="json")],
                            lambda: skirmish(db, actor.account_id, world_id, key, body))


@router.get("/api/v1/worlds/{world_id}/reports", response_model=list[BattleSummary])
def reports(world_id: UUID, db: DB, actor: Reader, offset: Annotated[int, Query(ge=0, le=100000)] = 0,
            limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[BattleSummary]:
    visible_world(db, world_id, actor.account_id, lock=False)
    rows = db.execute(select(Battle, func.count(BattleRound.sequence)).outerjoin(BattleRound, and_(
        BattleRound.world_id == Battle.world_id, BattleRound.battle_id == Battle.id)).where(
        Battle.world_id == world_id, Battle.account_id == actor.account_id).group_by(Battle.id)
        .order_by(Battle.game_us.desc(), Battle.id).offset(offset).limit(limit))
    return [summary(battle, count) for battle, count in rows]


@router.get("/api/v1/worlds/{world_id}/reports/{battle_id}", response_model=Union[CoalitionBattleDetail, BattleDetail])
def report(world_id: UUID, battle_id: UUID, db: DB, actor: Reader) -> CoalitionBattleDetail | BattleDetail:
    world = visible_world(db, world_id, actor.account_id, lock=False)
    return detail(db, own_battle(db, world, actor.account_id, battle_id))


@router.get("/api/v1/worlds/{world_id}/reports/{battle_id}/replay", response_model=ReplayView)
def check(world_id: UUID, battle_id: UUID, db: DB, actor: Reader) -> ReplayView:
    world = visible_world(db, world_id, actor.account_id, lock=False)
    battle = own_battle(db, world, actor.account_id, battle_id)
    rate_limit(str(actor.account_id), limit=20, namespace="battle-replay")
    return replay(db, battle)
