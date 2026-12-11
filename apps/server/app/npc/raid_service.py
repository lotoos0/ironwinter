"""Bounded camp departures, advance warning and physical raider return."""
from uuid import uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify
from app.combat.engine import HP_SCALE, Stack
from app.combat.snapshot import fingerprint
from app.content import Catalog, canonical
from app.economy.engine import ceil_div
from app.exploration.geography import circle
from app.exploration.mission_queue import plan_adapter
from app.exploration.models import CityPosition
from app.exploration.service import observe
from app.exploration.travel import initial_supplies, plan_travel
from app.npc.models import Camp
from app.npc.raids import Raid
from app.npc.service import camp_stacks, stacks_adapter
from app.weather.engine import HOUR_US
from app.worlds.models import World, WorldClock


def watch_city(db: Session, world: World, city: City, catalog: Catalog, at: int, sequence: int = 0) -> None:
    assert catalog.npc is not None and catalog.npc.raids is not None
    clock = db.get(WorldClock,world.id)
    assert clock is not None
    rules = catalog.npc.raids
    hours = rules.grace_real_hours if sequence == 0 else rules.interval_real_hours
    db.add(Raid(id=uuid5(city.id,f"npc-raid-1:{sequence}"),world_id=world.id,city_id=city.id,
        account_id=city.account_id,sequence=sequence,phase="watching",changed_us=at,due_us=at+hours*clock.speed*HOUR_US))
    db.flush()


def finish(db: Session, world: World, city: City, catalog: Catalog, raid: Raid, outcome: str | None = None) -> None:
    raid.phase = "completed"
    if outcome:
        raid.outcome = outcome
    db.flush()
    watch_city(db,world,city,catalog,raid.changed_us,raid.sequence+1)


def select_source(db: Session, world: World, city: City, catalog: Catalog) -> Camp | None:
    assert catalog.npc is not None and catalog.npc.raids is not None
    position = db.get(CityPosition,(world.id,city.id))
    assert position is not None
    radius = catalog.npc.raids.search_radius
    busy = set(db.scalars(select(Raid.camp_id).where(Raid.world_id==world.id,Raid.phase!="completed",Raid.camp_id.is_not(None))))
    camps = db.scalars(select(Camp).where(Camp.world_id==world.id,Camp.kind=="raider_camp",Camp.phase=="active",
        Camp.stage>=2,Camp.x.between(position.x-radius,position.x+radius),Camp.y.between(position.y-radius,position.y+radius)))
    possible = [c for c in camps if c.id not in busy and (c.x-position.x)**2+(c.y-position.y)**2<=radius**2
                and any(s.count>=2 for s in camp_stacks(c,catalog))]
    return min(possible,key=lambda c:((c.x-position.x)**2+(c.y-position.y)**2,c.id)) if possible else None


def depart(db: Session, world: World, city: City, catalog: Catalog, raid: Raid) -> None:
    assert catalog.npc is not None and catalog.military is not None and catalog.exploration is not None
    camp = db.get(Camp,raid.camp_id)
    if camp is None or camp.world_id!=world.id or camp.phase!="active" or camp.generation!=raid.generation:
        finish(db,world,city,catalog,raid,"source_defeated")
        return
    leaving, remaining = [], []
    for stack in camp_stacks(camp,catalog):
        count = stack.count//2
        if count:
            leaving.append(Stack(stack.identifier,stack.unit,count))
        if stack.count-count:
            remaining.append(Stack(stack.identifier,stack.unit,stack.count-count,stack.wound_milli))
    if not leaving:
        finish(db,world,city,catalog,raid,"source_empty")
        return
    target = db.get(CityPosition,(world.id,city.id))
    assert target is not None
    plan = plan_travel(world.seed,catalog.exploration,catalog.military,tuple(leaving),(camp.x,camp.y),(target.x,target.y),raid.changed_us)
    raid.supplies = initial_supplies(plan)  # Bounded explicit NPC supply source, not a player grant.
    payload = plan_adapter.dump_python(plan,mode="json")
    raid.plan, raid.plan_hash = payload, fingerprint(payload)
    raid.units = stacks_adapter.dump_python(tuple(leaving),mode="json")
    raid.origin = {**raid.origin,"stage":camp.stage}
    camp.units = stacks_adapter.dump_python(tuple(remaining),mode="json")
    camp.changed_us = raid.changed_us
    raid.phase = "outbound"
    raid.due_us = raid.changed_us+sum(plan.durations_us[:plan.turn_index])


def return_to_camp(db: Session, world: World, city: City, catalog: Catalog, raid: Raid) -> None:
    assert catalog.military is not None
    camp = db.get(Camp,raid.camp_id)
    if camp is not None and camp.world_id==world.id and camp.phase=="active" and camp.generation==raid.generation:
        combined = {s.unit:s for s in camp_stacks(camp,catalog)}
        for stack in stacks_adapter.validate_json(canonical(raid.units),strict=True):
            before = combined.get(stack.unit,Stack(stack.identifier,stack.unit,0))
            hp = catalog.military.units[stack.unit].hp*HP_SCALE
            health = (before.count+stack.count)*hp-before.wound_milli-stack.wound_milli
            count = ceil_div(health,hp)
            combined[stack.unit] = Stack(stack.identifier,stack.unit,count,count*hp-health)
        camp.units = stacks_adapter.dump_python(tuple(combined[k] for k in sorted(combined)),mode="json")
        camp.changed_us = raid.changed_us
        salvage = camp.salvage.copy()
        for resource,amount in raid.loot.items():
            salvage[resource] = min(catalog.base_capacity*catalog.quantity_scale,salvage.get(resource,0)+amount)
        camp.salvage = salvage
    raid.units,raid.supplies = [],{}
    finish(db,world,city,catalog,raid)


def apply_raid_event(db: Session, world: World, city: City, catalog: Catalog, raid: Raid) -> None:
    assert catalog.npc is not None and catalog.npc.raids is not None
    clock = db.get(WorldClock,world.id)
    assert clock is not None
    if (raid.world_id,raid.city_id,raid.account_id)!=(world.id,city.id,city.account_id) or raid.phase=="completed":
        raise RuntimeError("Invalid raid event")
    raid.changed_us = raid.due_us
    arriving = raid.phase == 'outbound'
    if raid.phase=="watching":
        camp = select_source(db,world,city,catalog)
        if camp is None:
            raid.due_us += catalog.npc.raids.interval_real_hours*clock.speed*HOUR_US
        else:
            raid.camp_id,raid.generation = camp.id,camp.generation
            raid.origin = {"x":camp.x,"y":camp.y}
            raid.phase = "warning"
            raid.due_us += catalog.npc.raids.warning_real_hours*clock.speed*HOUR_US
            observe(db,world,city.account_id,circle((camp.x,camp.y),0),raid.changed_us)
    elif raid.phase=="warning":
        depart(db,world,city,catalog,raid)
    elif raid.phase=="outbound":
        from app.npc.raid_combat import fight
        fight(db,world,city,catalog,raid)
    else:
        from app.npc.raid_combat import consume_return
        consume_return(catalog,raid)
        return_to_camp(db,world,city,catalog,raid)
    clock.revision += 1
    if arriving and raid.battle_id is not None:
        from app.diplomacy.reinforcement_raid_models import ReinforcementRaidParticipant
        for participant in db.scalars(select(ReinforcementRaidParticipant).where(
                ReinforcementRaidParticipant.world_id == world.id,
                ReinforcementRaidParticipant.raid_id == raid.id,
                ReinforcementRaidParticipant.role == 'reinforcement')):
            provider = db.get(City, participant.city_id)
            assert provider is not None
            notify(db, provider, clock, 'battle_completed', participant.battle_id)
    if arriving and raid.battle_id is not None and catalog.recovery is not None:
        from app.combat.models import Battle
        from app.diplomacy.recovery_service import record
        battle = db.get(Battle, raid.battle_id)
        assert battle is not None
        record(db, world, city, catalog, battle, clock.revision)
    notify(db,city,clock,"npc_raid_changed",raid.id)
    db.flush()
