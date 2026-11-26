"""Atomic tile arrivals; the city timeline must stop at these boundaries."""
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.snapshot import fingerprint
from app.content import Catalog, canonical
from app.economy.engine import Trace, change_stock
from app.economy.persistence import load_state, save_state
from app.exploration.geography import circle
from app.exploration.missions import Mission
from app.exploration.service import observe
from app.exploration.travel import TravelPlan, consume
from app.military.models import Army
from app.simulation.models import Outbox
from app.worlds.models import World, WorldClock

plan_adapter: TypeAdapter[TravelPlan] = TypeAdapter(TravelPlan)


def decode(mission: Mission) -> TravelPlan:
    if fingerprint(mission.plan) != mission.plan_hash:
        raise RuntimeError("Mission plan integrity failure")
    plan = plan_adapter.validate_json(canonical(mission.plan), strict=True)
    if (plan.algorithm != "travel-1" or len(plan.points) != len(plan.durations_us) + 1
            or not 0 < plan.turn_index < len(plan.points) - 1
            or not 0 <= mission.step < len(plan.points) or any(d <= 0 for d in plan.durations_us)):
        raise RuntimeError("Invalid mission plan")
    return plan


def next_mission(db: Session, world_id: UUID, city_id: UUID) -> Mission | None:
    return db.scalar(select(Mission).where(Mission.world_id == world_id, Mission.city_id == city_id,
        Mission.status != "completed").order_by(Mission.due_us, Mission.id).limit(1))


def apply_step(db: Session, world: World, city: City, catalog: Catalog, mission: Mission) -> None:
    from app.economy.kernel import replan_city
    if mission.world_id != world.id or mission.city_id != city.id or mission.catalog_id != world.catalog_id:
        raise RuntimeError("Cross-world mission settlement")
    plan = decode(mission)
    army = db.get(Army, mission.army_id)
    if army is None or army.status != "deployed" or army.account_id != city.account_id:
        raise RuntimeError("Mission army state changed")
    state = load_state(db, world, city, catalog)
    if state.time_us != mission.due_us or mission.status == "completed":
        raise RuntimeError("Mission not at its exact timeline boundary")
    due = mission.due_us
    mission.supplies = consume(plan, mission.supplies, due - mission.settled_us)
    mission.settled_us = due
    mission.step += 1
    observe(db, world, city.account_id, circle(plan.points[mission.step], plan.vision), due)
    if mission.step == len(plan.points) - 1:
        assert state.plan is not None
        trace, returned = Trace(), {}
        for resource, amount in mission.supplies.items():
            room = max(0, state.plan.capacities[resource] - state.total(resource))
            credited = min(amount, room)
            change_stock(state, resource, credited, "mission_supply_return", trace)
            returned[resource] = credited
        save_state(db, world, city, catalog, state, trace, mission.id)
        mission.returned = returned
        mission.status, army.status = "completed", "stationed"
        mission.supplies = {"food": 0, "fuel": 0}
        db.flush()
        replan_city(db, world, city, catalog)
        kind = "mission_completed"
    else:
        mission.status = "returning" if mission.step >= plan.turn_index else "outbound"
        mission.due_us = due + plan.durations_us[mission.step]
        kind = "scout_arrived" if mission.step == plan.turn_index else "scout_observed"
    clock = db.get(WorldClock, world.id)
    assert clock is not None
    clock.revision += 1
    db.add(Outbox(world_id=world.id, account_id=city.account_id, revision=clock.revision,
        kind=kind, payload={"entity_id": str(mission.id)}, published=False))
    db.flush()
