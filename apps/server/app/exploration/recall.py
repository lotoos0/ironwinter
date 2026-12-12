"""Owner commands request recall; the durable arrival queue performs the turn."""
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.service import notify, world_clock
from app.combat.engine import Stack
from app.combat.snapshot import fingerprint
from app.content import Catalog
from app.exploration.missions import Mission
from app.exploration.travel import TravelPlan, plan_return
from app.military.models import UnitStack
from app.military.service import prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view


def request_recall(db: Session, world: World, account_id: UUID, mission_id: UUID, body: Command) -> CommandResult:
    city, catalog, now = prepare(db, world, account_id, body)
    mission = db.get(Mission, mission_id)
    if mission is None or (mission.world_id, mission.city_id, mission.account_id) != (world.id, city.id, account_id):
        raise HTTPException(404, "mission_not_found")
    if mission.status != "outbound":
        raise HTTPException(409, "mission_already_returning")
    if mission.recall_requested_us is not None:
        raise HTTPException(409, "mission_recall_requested")
    clock = world_clock(db, world)
    mission.recall_requested_us = game_time(clock, now)
    if mission.kind == 'intercept':
        from app.diplomacy.patrols import recall_waiting
        recall_waiting(db, world, city, catalog, mission, mission.recall_requested_us)
    if mission.kind == 'reinforce':
        from app.diplomacy.reinforcements import settle_wait, waiting
        from app.exploration.mission_queue import decode
        if waiting(mission, decode(mission)):
            settle_wait(db, world, city, catalog, mission, mission.recall_requested_us, recalled=True, announce=False)
    clock.revision += 1
    notify(db, city, clock, "mission_recall_requested", mission.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={"mission_id": str(mission.id)})


def turn_home(db: Session, world: World, catalog: Catalog, mission: Mission, plan: TravelPlan, due_us: int,
              *, outcome: str = 'recalled') -> TravelPlan:
    from app.exploration.mission_queue import dispatch_plan, plan_adapter
    assert catalog.exploration is not None and catalog.military is not None
    stacks = tuple(Stack(s.unit, s.unit, s.count, s.wound_milli) for s in db.scalars(select(UnitStack).where(
        UnitStack.world_id == world.id, UnitStack.army_id == mission.army_id, UnitStack.count > 0).order_by(UnitStack.unit)))
    original = dispatch_plan(mission)
    home, position = original.points[0], plan.points[mission.step]
    rail_path = None
    if plan.algorithm == 'rail-travel-1':
        from app.diplomacy.escort_travel import EscortPlan, retrace
        rail_path = (plan.points[mission.step:] if mission.return_plan or mission.step >= original.turn_index
            else tuple(reversed(plan.points[:mission.step + 1])))
        if isinstance(plan, EscortPlan):
            rail_path = retrace(plan.points[:mission.step + 1])
    if position == home:
        returning = TravelPlan(plan.algorithm, (home,), (), 0, plan.food_per_hour,
                               plan.fuel_per_hour, plan.cargo_milli, plan.vision, plan.speed, plan.modifiers)
    else:
        returning = plan_return(world.seed, catalog.exploration, catalog.military, stacks,
                                position, home, due_us, modifiers=plan.modifiers,
                                rail_path=rail_path)
    payload = plan_adapter.dump_python(returning, mode="json")
    mission.return_plan, mission.return_plan_hash = payload, fingerprint(payload)
    mission.recalled_us = due_us
    mission.step = 0
    mission.outcome = outcome
    return returning
