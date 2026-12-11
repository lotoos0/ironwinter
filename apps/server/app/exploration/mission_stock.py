"""Persisted carried provisions and real troop attrition at mission boundaries."""
from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.content import Catalog, RESOURCE_IDS, canonical
from app.economy.engine import INVENTORY_DENOMINATOR as Q, ceil_div
from app.exploration.missions import Mission
from app.exploration.provisions import Provisions, consume_carried
from app.exploration.travel import TravelPlan
from app.military.models import UnitLedger, UnitStack
from app.weather.engine import HOUR_US
from app.worlds.models import World

provisions_adapter: TypeAdapter[Provisions] = TypeAdapter(Provisions)


def current_vision(db: Session, world: World, catalog: Catalog, mission: Mission) -> int:
    from app.exploration.mission_queue import dispatch_plan
    assert catalog.military is not None
    units = list(db.scalars(select(UnitStack.unit).where(UnitStack.world_id == world.id,
        UnitStack.army_id == mission.army_id, UnitStack.count > 0)))
    base = min(4, 2 + max(catalog.military.units[unit].recon for unit in units) // 20) if units else 0
    return dispatch_plan(mission).modifiers.vision(base) if units else 0


def stock_state(mission: Mission, plan: TravelPlan) -> Provisions:
    if not mission.provisions:
        return Provisions(plan.food_per_hour,plan.fuel_per_hour,plan.cargo_milli)
    return provisions_adapter.validate_json(canonical(mission.provisions),strict=True)


def save_stock(mission: Mission, stock: Provisions) -> None:
    mission.provisions=provisions_adapter.dump_python(stock,mode="json")


def refresh_rates(db: Session, world: World, catalog: Catalog, mission: Mission, stock: Provisions) -> int:
    from app.exploration.mission_queue import dispatch_plan
    assert catalog.military is not None
    rows=list(db.scalars(select(UnitStack).where(UnitStack.world_id==world.id,UnitStack.army_id==mission.army_id)))
    stock.food_rate=sum(s.count*catalog.military.units[s.unit].food_per_hour for s in rows)
    modifiers = dispatch_plan(mission).modifiers
    stock.fuel_rate=modifiers.fuel(sum(s.count*catalog.military.units[s.unit].fuel_per_hour for s in rows))
    stock.cargo_milli=modifiers.cargo(sum(s.count*catalog.military.units[s.unit].cargo*1000 for s in rows))
    if mission.personnel:
        assert catalog.outposts is not None and catalog.survival is not None
        stock.food_rate += mission.personnel * catalog.survival.food_per_person_hour
        stock.cargo_milli = max(0, stock.cargo_milli - mission.personnel * catalog.outposts.crew_bulk_milli)
    priority=catalog.npc.loot_priority if catalog.npc else list(RESOURCE_IDS)
    from app.commanders.loot_persistence import fit_mission
    fit_mission(mission, catalog, stock, priority)
    # Survivor rates and fitted stocks decide the next leg. A removed last
    # fuel user cannot leave infantry slow; fitting may also empty fuel.
    mission.supplies = consume_carried(stock, mission.supplies, 0)
    return sum(s.count for s in rows)


def attrition(db: Session, world: World, city: City, catalog: Catalog, mission: Mission, stock: Provisions) -> int:
    assert catalog.military is not None
    hours,stock.hungry_us=divmod(stock.hungry_us,HOUR_US)
    rows=list(db.scalars(select(UnitStack).where(UnitStack.world_id==world.id,UnitStack.army_id==mission.army_id).order_by(UnitStack.unit)))
    losses: dict[str,int]={}
    for _ in range(hours):
        remaining=ceil_div(sum(s.count for s in rows)*5,100)
        if remaining==0:
            break
        for stack in rows:
            lost=min(stack.count,remaining)
            stack.count-=lost
            remaining-=lost
            if stack.count==0:
                stack.wound_milli=0
            if lost:
                losses[stack.unit]=losses.get(stack.unit,0)+lost
                city.population-=lost*catalog.military.units[stack.unit].manpower
    for unit,count in losses.items():
        db.add(UnitLedger(world_id=world.id,army_id=mission.army_id,unit=unit,delta=-count,
            reason="mission_attrition",correlation_id=mission.id,game_us=mission.settled_us))
    db.flush()
    return refresh_rates(db,world,catalog,mission,stock)


def abandon_all(mission: Mission, stock: Provisions) -> None:
    from app.commanders.loot_persistence import abandon
    abandon(mission)
    for resource,amount in mission.supplies.items():
        stock.abandoned[resource]=stock.abandoned.get(resource,0)+amount
    for resource,amount in mission.loot.items():
        stock.abandoned[resource]=stock.abandoned.get(resource,0)+amount*Q
    mission.supplies={"food":0,"fuel":0}
    mission.loot={}
