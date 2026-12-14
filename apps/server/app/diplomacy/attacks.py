"""Validated physical city-attack dispatch and minimal party-only history."""
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, own_city, world_clock
from app.content import Catalog
from app.diplomacy.attack_models import CityAttack
from app.diplomacy.hostility import Authorization, authorize
from app.diplomacy.models import RelationEvent
from app.diplomacy.protection import party
from app.diplomacy.relations import latest, state
from app.diplomacy.targeting import visible_at
from app.diplomacy.treaties import Pair
from app.exploration.mission_queue import dispatch_plan
from app.exploration.mission_schemas import DispatchScout, MissionQuote
from app.exploration.mission_service import launch, quoted_plan
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.schemas import Position
from app.military.service import own_army, prepare
from app.npc.timeline import next_event
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, member, world_catalog


class AttackCommand(Command):
    army_id: UUID
    target_city_id: UUID
    expected_pair_revision: int = Field(strict=True, ge=0)
    confirm_losses: Literal[True]

    @field_validator('confirm_losses', mode='before')
    @classmethod
    def actual_confirmation(cls, value: object) -> bool:
        if value is not True:
            raise ValueError('Explicit loss confirmation is required')
        return True


class AttackQuote(MissionQuote):
    target_city_id: UUID
    target_city_name: str
    pair_revision: int
    world_revision: int


class AttackView(BaseModel):
    mission_id: UUID
    other_city_id: UUID
    other_city_name: str
    issued_us: int
    scheduled_arrival_us: int
    outcome: str | None
    battle_id: UUID | None


def target(db: Session, world: World, city: City, catalog: Catalog, other_id: UUID,
           at_us: int) -> tuple[City, CityPosition, Pair, Authorization]:
    if catalog.city_combat is None:
        raise HTTPException(409, 'city_combat_not_active')
    other = db.get(City, other_id)
    if other is None or other.world_id != world.id or other.account_id == city.account_id:
        raise HTTPException(404, 'attack_target_not_found')
    position = db.get(CityPosition, (world.id, other.id))
    if position is None or not visible_at(db, world, city, catalog, (position.x, position.y), at_us):
        raise HTTPException(404, 'attack_target_not_found')
    pair = state(city.id, other.id, latest(db, world, city.id, other.id))
    allowed = authorize(party(db, world, city, catalog), party(db, world, other, catalog),
        pair.relation, at_us, phase='dispatch', visible=True)
    if not allowed.allowed:
        # A visible target does not grant access to private protection details.
        raise HTTPException(409, 'hostile_action_denied')
    return other, position, pair, allowed


def quote(db: Session, world: World, actor: UUID, army_id: UUID, target_city_id: UUID) -> AttackQuote:
    member(db, world.id, actor)
    city, catalog = own_city(db, world.id, actor), world_catalog(db, world)
    clock = world_clock(db, world)
    at = game_time(clock, datetime.now(UTC))
    event = next_event(db, world, catalog) if catalog.npc else None
    if event is not None and event.due_us <= at:
        raise HTTPException(409, 'catchup_pending')
    other, position, pair, _ = target(db, world, city, catalog, target_city_id, at)
    plan = quoted_plan(db, world, city, catalog, DispatchScout(army_id=army_id, x=position.x, y=position.y), at)
    return AttackQuote(army_id=army_id, target=Position(x=position.x, y=position.y), duration_us=plan.duration_us,
        outward_us=sum(plan.durations_us[:plan.turn_index]), cost=plan.costs, cargo_milli=plan.cargo_milli,
        vision=plan.vision, speed=plan.speed, modifiers=plan.modifiers, target_city_id=other.id,
        target_city_name=other.name, pair_revision=pair.revision, world_revision=clock.revision)


def dispatch(db: Session, world: World, actor: UUID, key: UUID, body: AttackCommand) -> CommandResult:
    city, catalog, now = prepare(db, world, actor, body)
    return launch_attack(db, world, city, catalog, now, key, body)


def launch_attack(db: Session, world: World, city: City, catalog: Catalog, now: datetime,
                  key: UUID, body: AttackCommand) -> CommandResult:
    actor = city.account_id
    clock = world_clock(db, world)
    at = game_time(clock, now)
    other, position, pair, allowed = target(db, world, city, catalog, body.target_city_id, at)
    if body.expected_pair_revision != pair.revision:
        raise HTTPException(409, 'diplomatic_state_conflict')
    assert catalog.city_combat is not None
    active = db.scalar(select(func.count()).select_from(CityAttack).join(Mission,
        (Mission.world_id == CityAttack.world_id) & (Mission.id == CityAttack.mission_id)).where(
            CityAttack.world_id == world.id, CityAttack.city_id == city.id, Mission.status != 'completed')) or 0
    if active >= catalog.city_combat.maximum_active_orders:
        raise HTTPException(409, 'city_attack_capacity')
    plan = quoted_plan(db, world, city, catalog,
        DispatchScout(army_id=body.army_id, x=position.x, y=position.y), at)
    army = own_army(db, city, body.army_id)
    mission = launch(db, world, city, catalog, actor, army, key, plan, at, kind='city_attack')
    mission.cargo_reason = 'city_attack_loot'
    clock.revision += 1
    event_id = uuid5(mission.id, 'hostile-dispatch')
    db.add(RelationEvent(id=event_id, world_id=world.id, catalog_id=world.catalog_id,
        first_city_id=pair.first, second_city_id=pair.second, actor_city_id=city.id, actor_account_id=actor,
        relation=allowed.relation_after, action='hostile_dispatch', pair_revision=pair.revision+1,
        world_revision=clock.revision, issued_us=at, proposal_id=None, proposer_city_id=None, proposed_relation=None))
    db.flush()
    db.add(CityAttack(world_id=world.id, mission_id=mission.id, city_id=city.id, account_id=actor,
        target_city_id=other.id, target_account_id=other.account_id, catalog_id=world.catalog_id,
        relation_event_id=event_id, issued_us=at))
    db.flush()
    notify(db, city, clock, 'city_attack_dispatched', mission.id)
    from app.diplomacy.reinforcements import wake_pair
    wake_pair(db, world, catalog, city.id, other.id, at)
    notify(db, other, clock, 'city_attack_incoming', mission.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={'mission_id': str(mission.id)})


def history(db: Session, world: World, actor: UUID, direction: Literal['outgoing', 'incoming'],
            offset: int, limit: int) -> list[AttackView]:
    member(db, world.id, actor)
    city, catalog = own_city(db, world.id, actor), world_catalog(db, world)
    if catalog.city_combat is None:
        raise HTTPException(409, 'city_combat_not_active')
    if not 0 <= offset <= 100000 or not 1 <= limit <= 50:
        raise ValueError('Invalid city attack page')
    incoming = direction == 'incoming'
    rows = db.execute(select(CityAttack, City.name, Mission).join(City,
        City.id == (CityAttack.city_id if incoming else CityAttack.target_city_id)).join(Mission,
            (Mission.world_id == CityAttack.world_id) & (Mission.id == CityAttack.mission_id)).where(
                CityAttack.world_id == world.id, (CityAttack.target_city_id if incoming else CityAttack.city_id) == city.id)
        .order_by(CityAttack.issued_us.desc(), CityAttack.mission_id).offset(offset).limit(limit))
    result = []
    for order, name, mission in rows:
        plan = dispatch_plan(mission)
        result.append(AttackView(mission_id=mission.id,
            other_city_id=order.city_id if incoming else order.target_city_id, other_city_name=name,
            issued_us=order.issued_us, scheduled_arrival_us=mission.started_us+sum(plan.durations_us[:plan.turn_index]),
            outcome=order.outcome, battle_id=order.defender_battle_id if incoming else order.attacker_battle_id))
    return result
