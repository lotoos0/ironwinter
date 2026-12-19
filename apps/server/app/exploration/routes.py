from typing import Annotated
import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from datetime import UTC, datetime

from app.exploration.schemas import MapView
from app.exploration.service import map_view
from app.models import LoginSession
from app.database import projection_slot
from app.security import DB, command_session, current_session, rate_limit
from app.worlds.service import execute_command, member, visible_world, world_catalog
from app.worlds.schemas import Command, CommandResult
from app.worlds.routes import Key
from app.cities.service import world_clock
from app.exploration.mission_schemas import DispatchBossClaim, DispatchExpedition, DispatchScout, MissionQuote, MissionView
from app.exploration.mission_schemas import ReinforcementView
from app.diplomacy.reinforcement_models import ReinforcementOrder, ReinforcementStation
from app.exploration.mission_service import boss_claim_quote, dispatch, expedition_quote, mission_view, quote
from app.exploration.missions import Mission
from app.military.models import Army
from app.simulation.clock import game_time
from app.exploration.recall import request_recall
from app.npc.raid_views import RaidHistory, history
from app.npc.boss_views import BossRewardView, history as boss_history
from app.outposts.schemas import FoundOutpost, FoundQuote, OutpostKind
from app.outposts.founding import quote as founding_quote, dispatch as dispatch_founding
from app.outposts.schemas import OutpostHistory, OutpostOrder, OutpostOrderQuote
from app.outposts.transfers import quote as transfer_quote, dispatch as dispatch_transfer
from app.outposts.views import history as outpost_history
from app.logistics import supply_service
from app.logistics.supply_models import SupplyDelivery
from app.logistics.supply_schemas import DispatchSupply, SupplyQuote

router = APIRouter(prefix="/api/v1/worlds", tags=["exploration"])
Reader = Annotated[LoginSession, Depends(current_session)]
Commander = Annotated[LoginSession, Depends(command_session)]


@router.get('/{world_id}/missions/supply-quote', response_model=SupplyQuote)
def preview_field_supply(world_id: UUID, army_id: UUID, recipient_id: UUID, db: DB, actor: Reader,
                         goods: Annotated[str, Query(max_length=128)] = '{}') -> SupplyQuote:
    rate_limit(str(actor.account_id), limit=30, namespace='mission-quote')
    try:
        body = DispatchSupply.model_validate({'army_id': army_id, 'recipient_id': recipient_id, 'goods': json.loads(goods)})
    except ValueError as error:
        raise HTTPException(422, 'invalid_field_supply_goods') from error
    return supply_service.quote(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id, body)


@router.post('/{world_id}/missions/supply', response_model=CommandResult)
def dispatch_field_supply(world_id: UUID, body: DispatchSupply, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ['field-supply', str(world_id), body.model_dump(mode='json')],
        lambda: supply_service.dispatch(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, key, body))


@router.get("/{world_id}/outposts", response_model=OutpostHistory)
def own_outposts(world_id: UUID, db: DB, actor: Reader) -> OutpostHistory:
    return outpost_history(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id)


@router.get("/{world_id}/outposts/order-quote", response_model=OutpostOrderQuote)
def preview_outpost_order(world_id: UUID, army_id: UUID, outpost_id: UUID,
                         operation: Annotated[str, Query(max_length=10)], db: DB, actor: Reader,
                         goods: Annotated[str, Query(max_length=512)] = "{}",
                         target_level: Annotated[int | None, Query(ge=2, le=20)] = None) -> OutpostOrderQuote:
    rate_limit(str(actor.account_id), limit=30, namespace="mission-quote")
    try:
        body = OutpostOrder.model_validate({"army_id": army_id, "outpost_id": outpost_id,
            "operation": operation, "goods": json.loads(goods), "target_level": target_level})
    except ValueError as error:
        raise HTTPException(422, "invalid_outpost_order") from error
    return transfer_quote(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id, body)


@router.post("/{world_id}/outposts/order", response_model=CommandResult)
def outpost_order(world_id: UUID, body: OutpostOrder, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["outpost-order", str(world_id), body.model_dump(mode="json")],
        lambda: dispatch_transfer(db, visible_world(db, world_id, actor.account_id, lock=True),
                                  actor.account_id, key, body))


@router.get("/{world_id}/outposts/founding-quote", response_model=FoundQuote)
def preview_founding(world_id: UUID, army_id: UUID, kind: OutpostKind,
                     x: Annotated[int, Query(ge=0, le=255)],
                     y: Annotated[int, Query(ge=0, le=255)], db: DB, actor: Reader) -> FoundQuote:
    rate_limit(str(actor.account_id), limit=30, namespace="mission-quote")
    return founding_quote(db, visible_world(db, world_id, actor.account_id, lock=False),
        actor.account_id, FoundOutpost(army_id=army_id, kind=kind, x=x, y=y, name="Quote"))


@router.post("/{world_id}/outposts/found", response_model=CommandResult)
def found_outpost(world_id: UUID, body: FoundOutpost, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["outpost-found", str(world_id), body.model_dump(mode="json")],
        lambda: dispatch_founding(db, visible_world(db, world_id, actor.account_id, lock=True),
                                 actor.account_id, key, body))


@router.get("/{world_id}/npc/boss-rewards",response_model=list[BossRewardView])
def boss_rewards(world_id: UUID,db: DB,actor: Reader,
                 offset: Annotated[int,Query(ge=0,le=100000)]=0,limit: Annotated[int,Query(ge=1,le=50)]=25) -> list[BossRewardView]:
    world = visible_world(db,world_id,actor.account_id,lock=False)
    member(db,world.id,actor.account_id)
    return boss_history(db,world,actor.account_id,game_time(world_clock(db,world),datetime.now(UTC)),offset,limit)


@router.get("/{world_id}/missions/boss-claim-quote",response_model=MissionQuote)
def preview_boss_claim(world_id: UUID,army_id: UUID,reward_id: UUID,db: DB,actor: Reader) -> MissionQuote:
    rate_limit(str(actor.account_id),limit=30,namespace="mission-quote")
    return boss_claim_quote(db,visible_world(db,world_id,actor.account_id,lock=False),actor.account_id,army_id,reward_id)


@router.post("/{world_id}/missions/boss-claim",response_model=CommandResult)
def boss_claim(world_id: UUID,body: DispatchBossClaim,db: DB,actor: Commander,key: Key) -> CommandResult:
    return execute_command(db,actor.account_id,key,["boss-claim",str(world_id),body.model_dump(mode="json")],
        lambda:dispatch(db,visible_world(db,world_id,actor.account_id,lock=True),actor.account_id,key,body))


@router.get("/{world_id}/npc/raids",response_model=RaidHistory)
def raids(world_id: UUID,db: DB,actor: Reader,
          offset: Annotated[int,Query(ge=0,le=100000)]=0,limit: Annotated[int,Query(ge=1,le=50)]=25) -> RaidHistory:
    world = visible_world(db,world_id,actor.account_id,lock=False)
    member(db,world.id,actor.account_id)
    return history(db,world,actor.account_id,world_catalog(db,world),offset,limit)


@router.get("/{world_id}/map", response_model=MapView, dependencies=[Depends(projection_slot, scope="function")])
def chunk(world_id: UUID, db: DB, actor: Reader,
          x: Annotated[int | None, Query(ge=0, le=255)] = None,
          y: Annotated[int | None, Query(ge=0, le=255)] = None,
          width: Annotated[int, Query(ge=1, le=32)] = 16,
          height: Annotated[int, Query(ge=1, le=32)] = 16) -> MapView:
    world = visible_world(db, world_id, actor.account_id, lock=False)
    member(db, world.id, actor.account_id)
    catalog=world_catalog(db,world)
    rules = catalog.exploration
    if rules is None:
        raise HTTPException(409, "exploration_not_active")
    rate_limit(str(actor.account_id), limit=120, namespace="map-read")
    return map_view(db, world, actor.account_id, catalog, x, y, width, height)


@router.get("/{world_id}/missions/quote", response_model=MissionQuote)
def preview(world_id: UUID, army_id: UUID, x: Annotated[int, Query(ge=0, le=255)],
            y: Annotated[int, Query(ge=0, le=255)], db: DB, actor: Reader) -> MissionQuote:
    rate_limit(str(actor.account_id), limit=30, namespace="mission-quote")
    return quote(db, visible_world(db, world_id, actor.account_id, lock=False), actor.account_id,
                 DispatchScout(army_id=army_id, x=x, y=y))


@router.post("/{world_id}/missions/scout", response_model=CommandResult)
def scout(world_id: UUID, body: DispatchScout, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["scout", str(world_id), body.model_dump(mode="json")],
        lambda: dispatch(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, key, body))


@router.get("/{world_id}/missions/expedition-quote",response_model=MissionQuote)
def preview_expedition(world_id: UUID,army_id: UUID,camp_id: UUID,db: DB,actor: Reader) -> MissionQuote:
    rate_limit(str(actor.account_id),limit=30,namespace="mission-quote")
    return expedition_quote(db,visible_world(db,world_id,actor.account_id,lock=False),actor.account_id,army_id,camp_id)


@router.post("/{world_id}/missions/expedition",response_model=CommandResult)
def expedition(world_id: UUID,body: DispatchExpedition,db: DB,actor: Commander,key: Key) -> CommandResult:
    return execute_command(db,actor.account_id,key,["expedition",str(world_id),body.model_dump(mode="json")],
        lambda:dispatch(db,visible_world(db,world_id,actor.account_id,lock=True),actor.account_id,key,body))


@router.get("/{world_id}/missions", response_model=list[MissionView])
def missions(world_id: UUID, db: DB, actor: Reader,
             offset: Annotated[int, Query(ge=0, le=100000)] = 0,
             limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[MissionView]:
    world = visible_world(db, world_id, actor.account_id, lock=False)
    member(db, world.id, actor.account_id)
    now = game_time(world_clock(db, world), datetime.now(UTC))
    rows = db.execute(select(Mission, Army, ReinforcementOrder, ReinforcementStation).join(Army, Army.id == Mission.army_id)
        .outerjoin(ReinforcementOrder, (ReinforcementOrder.world_id == Mission.world_id) &
            (ReinforcementOrder.mission_id == Mission.id))
        .outerjoin(ReinforcementStation, (ReinforcementStation.world_id == Mission.world_id) &
            (ReinforcementStation.mission_id == Mission.id)).where(
        Mission.world_id == world.id, Mission.account_id == actor.account_id)
        .order_by((Mission.status == "completed"), Mission.started_us.desc(), Mission.id).offset(offset).limit(limit))
    views = []
    for mission, army, order, station in rows:
        item = mission_view(mission, army, now)
        if mission.kind == 'reinforce':
            if (order is None or station is None or
                    (order.account_id, order.city_id, order.army_id, order.catalog_id, order.plan_hash) !=
                    (actor.account_id, mission.city_id, mission.army_id, world.catalog_id, mission.plan_hash)):
                raise RuntimeError('Private reinforcement view lost its scoped native acceptance')
            phase = ('completed' if mission.status == 'completed' else
                'returning' if mission.status == 'returning' else
                'station' if station.arrived_us is not None and station.closed_us is None else 'approach')
            if phase == 'station' and (item.position.x, item.position.y) != (order.x, order.y):
                raise RuntimeError('Private reinforcement view lost its held native position')
            item.reinforcement = ReinforcementView.model_validate({'phase': phase, 'arrived_us': station.arrived_us,
                'expires_us': station.expires_us, 'closed_us': station.closed_us, 'outcome': station.outcome})
        views.append(item)
    if world_catalog(db, world).field_supply is not None:
        identifiers = [v.id for v in views if v.kind == 'field_supply']
        by_id = {r.mission_id: r for r in db.scalars(select(SupplyDelivery).where(
            SupplyDelivery.world_id == world.id, SupplyDelivery.account_id == actor.account_id,
            SupplyDelivery.mission_id.in_(identifiers)))} if identifiers else {}
        for item in views:
            if item.kind == 'field_supply':
                row = by_id.get(item.id)
                if row is None:
                    raise RuntimeError('Private courier view lost its scoped delivery receipt')
                item.field_supply = supply_service.view(row)
    return views


@router.post("/{world_id}/missions/{mission_id}/recall", response_model=CommandResult)
def recall(world_id: UUID, mission_id: UUID, body: Command, db: DB, actor: Commander, key: Key) -> CommandResult:
    return execute_command(db, actor.account_id, key, ["recall", str(world_id), str(mission_id), body.model_dump(mode="json")],
        lambda: request_recall(db, visible_world(db, world_id, actor.account_id, lock=True), actor.account_id, mission_id, body))
