"""Authoritative unit/manpower accounting; caller holds the world lock."""
from dataclasses import dataclass, field
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.content import Catalog
from app.military.models import Army, UnitLedger, UnitStack
from app.simulation.models import Job
from app.worlds.models import Membership


@dataclass
class MilitaryTotals:
    mobilized: int = 0
    food_per_hour: int = 0
    fuel_per_hour: int = 0
    training_workers: dict[str, int] = field(default_factory=dict)


def garrison(db: Session, city: City) -> Army:
    army = db.scalar(select(Army).where(Army.world_id == city.world_id, Army.city_id == city.id,
                                        Army.kind == "garrison"))
    if army is None:
        army = Army(id=uuid4(), world_id=city.world_id, city_id=city.id, account_id=city.account_id,
                     name="Garrison", kind="garrison", status="stationed")
        db.add(army)
        db.flush()
    return army


def totals(db: Session, city: City, catalog: Catalog) -> MilitaryTotals:
    assert catalog.military is not None
    membership = db.get(Membership, (city.world_id, city.account_id))
    assert membership is not None
    faction = catalog.faction_profile(membership.faction)
    result = MilitaryTotals()
    rows = db.execute(select(UnitStack, Army.status).join(
        Army, (Army.world_id == UnitStack.world_id) & (Army.id == UnitStack.army_id)).where(
        Army.world_id == city.world_id, Army.city_id == city.id))
    for stack, status in rows:
        definition = catalog.military.units.get(stack.unit)
        if definition is None or stack.wound_milli >= definition.hp * 1000:
            raise RuntimeError("Unit stack disagrees with the immutable catalog")
        result.mobilized += stack.count * definition.manpower
        if status == "stationed":
            result.food_per_hour += stack.count * definition.food_per_hour
            result.fuel_per_hour += stack.count * faction.stationed_fuel(definition.fuel_per_hour)
    for job in db.scalars(select(Job).where(Job.world_id == city.world_id, Job.city_id == city.id,
                                             Job.status == "active", Job.kind == "recruitment")):
        definition = catalog.military.units.get(job.unit or "")
        if definition is None or job.reserved_manpower != job.unit_count * definition.manpower:
            raise RuntimeError("Recruitment manpower disagrees with the immutable catalog")
        result.mobilized += job.reserved_manpower
        result.food_per_hour += job.unit_count * definition.food_per_hour
        result.training_workers[str(job.id)] = definition.training_workers
    if catalog.outposts is not None:
        from app.exploration.missions import Mission
        from app.outposts.models import Outpost
        result.mobilized += db.scalar(select(func.coalesce(func.sum(Outpost.crew), 0)).where(
            Outpost.world_id == city.world_id, Outpost.city_id == city.id)) or 0
        result.mobilized += db.scalar(select(func.coalesce(func.sum(Mission.personnel), 0)).where(
            Mission.world_id == city.world_id, Mission.city_id == city.id,
            Mission.status != "completed")) or 0
    return result


def complete_recruitment(db: Session, city: City, job: Job, game_us: int) -> None:
    if job.world_id != city.world_id or job.city_id != city.id or job.kind != "recruitment" or job.unit is None:
        raise RuntimeError("Invalid recruitment completion")
    army = garrison(db, city)
    stack = db.get(UnitStack, (city.world_id, army.id, job.unit))
    if stack is None:
        stack = UnitStack(world_id=city.world_id, army_id=army.id, unit=job.unit, count=0, wound_milli=0)
        db.add(stack)
    stack.count += job.unit_count
    db.flush()
    db.add(UnitLedger(world_id=city.world_id, army_id=army.id, unit=job.unit, delta=job.unit_count,
                       reason="recruitment", correlation_id=job.id, game_us=game_us))
