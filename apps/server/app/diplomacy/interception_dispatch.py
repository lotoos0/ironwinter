"""Atomic internal interception launch; public activation awaits encounter runtime.

Only actual currently visible deployed formations can anchor an order. The
chosen patrol point is independent of the target's private future itinerary.
The caller owns commit/rollback and, eventually, the HTTP command receipt.
"""
from typing import Literal
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, world_clock
from app.diplomacy.interception import Transit, dispatch as authorize_dispatch
from app.diplomacy.interception_models import InterceptionOrder
from app.diplomacy.models import RelationEvent
from app.diplomacy.patrol_models import InterceptionPatrol
from app.diplomacy.protection import party
from app.diplomacy.relations import latest, state
from app.diplomacy.targeting import visible_at
from app.exploration.mission_queue import decode
from app.exploration.mission_schemas import DispatchScout
from app.exploration.mission_service import launch, quoted_plan
from app.exploration.missions import Mission
from app.military.models import Army, UnitStack
from app.military.service import own_army, prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, visible_world


class InterceptionCommand(Command):
    expected_revision: int | None = Field(default=None, strict=True, ge=0)
    army_id: UUID
    target_mission_id: UUID
    x: int = Field(strict=True, ge=0, le=255)
    y: int = Field(strict=True, ge=0, le=255)
    patrol_seconds: int = Field(strict=True, ge=0, le=86400)
    expected_pair_revision: int = Field(strict=True, ge=0)
    confirm_losses: Literal[True]

    @field_validator('confirm_losses', mode='before')
    @classmethod
    def actual_confirmation(cls, value: object) -> bool:
        if value is not True:
            raise ValueError('Explicit loss confirmation is required')
        return True


def dispatch(db: Session, world: World, actor: UUID, key: UUID, body: InterceptionCommand) -> CommandResult:
    # Serialize even internal callers; do not rely on a future transport wrapper
    # for the world lock, current fog, quota or relation revision.
    world = visible_world(db, world.id, actor, lock=True)
    city, catalog, now = prepare(db, world, actor, body)
    if catalog.interception is None:
        raise HTTPException(409, 'interception_not_active')
    clock = world_clock(db, world)
    at = game_time(clock, now)
    target = db.scalar(select(Mission).where(Mission.id == body.target_mission_id,
        Mission.world_id == world.id, Mission.catalog_id == world.catalog_id, Mission.account_id != actor,
        Mission.status != 'completed', Mission.settled_us <= at, Mission.due_us > at))
    if target is None:
        raise HTTPException(404, 'interception_target_not_found')
    other, target_army = db.get(City, target.city_id), db.get(Army, target.army_id)
    if (other is None or (other.world_id, other.account_id) != (world.id, target.account_id)
            or target_army is None or (target_army.world_id, target_army.city_id, target_army.account_id,
                target_army.status) != (world.id, other.id, other.account_id, 'deployed')
            or db.scalar(select(UnitStack.unit).where(UnitStack.world_id == world.id,
                UnitStack.army_id == target.army_id, UnitStack.count > 0).limit(1)) is None):
        raise HTTPException(404, 'interception_target_not_found')
    point = decode(target).points[target.step]
    if not visible_at(db, world, city, catalog, point, at):
        raise HTTPException(404, 'interception_target_not_found')
    pair = state(city.id, other.id, latest(db, world, city.id, other.id))
    decision = authorize_dispatch(party(db, world, city, catalog), body.army_id,
        Transit(party(db, world, other, catalog), target.id, target.army_id, point,
            target.settled_us, target.due_us, target.status), pair.relation, at,
        visible=True, meeting_point=(body.x, body.y))
    if not decision.allowed:
        raise HTTPException(409, 'hostile_action_denied')
    if body.expected_pair_revision != pair.revision:
        raise HTTPException(409, 'diplomatic_state_conflict')
    active = db.scalar(select(func.count()).select_from(InterceptionOrder).join(Mission,
        (Mission.world_id == InterceptionOrder.world_id) & (Mission.id == InterceptionOrder.mission_id)).where(
            InterceptionOrder.world_id == world.id, InterceptionOrder.city_id == city.id,
            Mission.status != 'completed')) or 0
    if active >= catalog.interception.maximum_active_orders:
        raise HTTPException(409, 'interception_capacity')
    plan = quoted_plan(db, world, city, catalog, DispatchScout(army_id=body.army_id, x=body.x, y=body.y), at,
        patrol_seconds=body.patrol_seconds)
    army = own_army(db, city, body.army_id)
    mission = launch(db, world, city, catalog, actor, army, key, plan, at, kind='intercept')
    clock.revision += 1
    event_id = uuid5(mission.id, 'hostile-dispatch')
    allowed = decision.authorization
    assert allowed is not None
    db.add(RelationEvent(id=event_id, world_id=world.id, catalog_id=world.catalog_id,
        first_city_id=pair.first, second_city_id=pair.second, actor_city_id=city.id, actor_account_id=actor,
        relation=allowed.relation_after, action='hostile_dispatch', pair_revision=pair.revision+1,
        world_revision=clock.revision, issued_us=at, proposal_id=None, proposer_city_id=None, proposed_relation=None))
    db.flush()
    db.add(InterceptionOrder(world_id=world.id, mission_id=mission.id, city_id=city.id, account_id=actor,
        army_id=army.id, catalog_id=world.catalog_id, plan_hash=mission.plan_hash,
        target_mission_id=target.id, target_city_id=other.id, target_account_id=other.account_id,
        target_army_id=target.army_id, target_kind=target.kind, target_started_us=target.started_us,
        target_plan_hash=target.plan_hash, relation_event_id=event_id, first_city_id=pair.first,
        second_city_id=pair.second, issued_us=at, target_settled_us=target.settled_us,
        target_due_us=target.due_us, target_step=target.step, observed_x=point[0], observed_y=point[1],
        x=body.x, y=body.y, patrol_seconds=body.patrol_seconds))
    db.flush()
    # Ambush orders are private. Discovery and any later actual battle determine
    # what the other owner can observe; dispatch does not reveal the chosen tile.
    db.add(InterceptionPatrol(world_id=world.id, mission_id=mission.id))
    db.flush()
    notify(db, city, clock, 'mission_dispatched', mission.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={'mission_id': str(mission.id)})
