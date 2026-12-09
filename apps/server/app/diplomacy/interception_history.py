"""Party-only histories: ambush orders stay private until an actual encounter."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.models import Battle
from app.diplomacy.interception_battles import InterceptionBattle
from app.diplomacy.interception_dispatch import available
from app.diplomacy.interception_models import InterceptionOrder
from app.diplomacy.patrol_models import InterceptionPatrol
from app.exploration.missions import Mission
from app.exploration.schemas import Position
from app.worlds.models import World


class InterceptionHistory(BaseModel):
    id: UUID
    mission_id: UUID
    target_mission_id: UUID | None
    other_city_id: UUID
    other_city_name: str
    position: Position
    observed_target: Position | None
    issued_us: int | None
    patrol_seconds: int | None
    arrived_us: int | None
    expires_us: int | None
    closed_us: int | None
    resolution: str | None
    phase: Literal['outbound', 'patrol', 'returning', 'completed'] | None
    mission_status: Literal['outbound', 'returning', 'completed']
    battle_id: UUID | None
    battle_result: Literal['victory', 'defeat', 'draw'] | None


def history(db: Session, world: World, actor: UUID, direction: Literal['outgoing', 'incoming'],
            offset: int, limit: int) -> list[InterceptionHistory]:
    city, _ = available(db, world, actor)
    if direction not in {'outgoing', 'incoming'} or not 0 <= offset <= 100000 or not 1 <= limit <= 50:
        raise ValueError('Invalid interception history page')
    incoming = direction == 'incoming'
    # Each role selects its OWN mission and report, with all authority filtering
    # before pagination. Incoming history has no unresolved-order join result.
    query = select(InterceptionOrder, Mission, InterceptionPatrol, InterceptionBattle, City.name, Battle).join(
        Mission, (Mission.world_id == InterceptionOrder.world_id) &
            (Mission.id == (InterceptionOrder.target_mission_id if incoming else InterceptionOrder.mission_id))).join(
        City, City.id == (InterceptionOrder.city_id if incoming else InterceptionOrder.target_city_id)).outerjoin(
        InterceptionPatrol, (InterceptionPatrol.world_id == InterceptionOrder.world_id) &
            (InterceptionPatrol.mission_id == InterceptionOrder.mission_id)).outerjoin(
        InterceptionBattle, (InterceptionBattle.world_id == InterceptionOrder.world_id) &
            (InterceptionBattle.mission_id == InterceptionOrder.mission_id)).outerjoin(
        Battle, (Battle.world_id == InterceptionOrder.world_id) & (Battle.account_id == actor) &
            (Battle.id == (InterceptionBattle.defender_battle_id if incoming else InterceptionBattle.attacker_battle_id)))
    query = query.where(InterceptionOrder.world_id == world.id, Mission.account_id == actor, Mission.city_id == city.id)
    if incoming:
        query = query.where(InterceptionBattle.target_city_id == city.id, Battle.id.is_not(None)).order_by(
            InterceptionBattle.settled_us.desc(), InterceptionBattle.mission_id)
    else:
        query = query.where(InterceptionOrder.city_id == city.id).order_by(
            InterceptionOrder.issued_us.desc(), InterceptionOrder.mission_id)
    result = []
    for order, mission, patrol, encounter, name, battle in db.execute(query.offset(offset).limit(limit)):
        outcome: Literal['victory', 'defeat', 'draw'] | None = None
        if battle is not None:
            outcome = ('draw' if battle.result['winner'] == 'draw' else
                'victory' if battle.result['winner'] == battle.snapshot['source_side'] else 'defeat')
        result.append(InterceptionHistory(id=battle.id if incoming else order.mission_id, mission_id=mission.id,
            target_mission_id=None if incoming else order.target_mission_id,
            other_city_id=order.city_id if incoming else order.target_city_id, other_city_name=name,
            position=Position(x=order.x, y=order.y),
            observed_target=None if incoming else Position(x=order.observed_x, y=order.observed_y),
            issued_us=None if incoming else order.issued_us, patrol_seconds=None if incoming else order.patrol_seconds,
            arrived_us=None if incoming or patrol is None else patrol.arrived_us,
            expires_us=None if incoming or patrol is None else patrol.expires_us,
            closed_us=encounter.settled_us if incoming else patrol.closed_us if patrol else None,
            resolution='battle' if incoming else patrol.outcome if patrol else None,
            phase=None if incoming else 'patrol' if mission.status == 'outbound' and patrol and patrol.arrived_us is not None and patrol.closed_us is None
                else mission.status, mission_status=mission.status,
            battle_id=battle.id if battle else None, battle_result=outcome))
    return result
