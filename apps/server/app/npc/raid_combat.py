"""Raid arrival uses the same deterministic resolver and real garrison effects."""
import hashlib
from uuid import uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City, Plot
from app.combat.engine import Environment, Side, Stack, simulate
from app.combat.recording import record_battle
from app.combat.service import apply_effects, defense_stacks, effective_catalog
from app.combat.snapshot import Snapshot, fingerprint
from app.content import Catalog, canonical
from app.economy.engine import Trace, change_stock, INVENTORY_DENOMINATOR as Q
from app.economy.kernel import replan_city
from app.economy.persistence import load_state, save_state
from app.exploration.geography import tile
from app.exploration.mission_queue import plan_adapter
from app.exploration.models import CityPosition
from app.exploration.provisions import Provisions, consume_carried, fit_cargo
from app.exploration.travel import TravelPlan
from app.military.persistence import garrison
from app.military.models import UnitStack
from app.npc.raids import Raid
from app.npc.service import stacks_adapter
from app.weather.engine import weather_at
from app.worlds.models import World


def decode_plan(raid: Raid) -> TravelPlan:
    if fingerprint(raid.plan)!=raid.plan_hash:
        raise RuntimeError("Raid plan integrity failure")
    return plan_adapter.validate_json(canonical(raid.plan),strict=True)


def carried_state(catalog: Catalog, raid: Raid) -> Provisions:
    assert catalog.military is not None
    stacks = stacks_adapter.validate_json(canonical(raid.units),strict=True)
    return Provisions(sum(s.count*catalog.military.units[s.unit].food_per_hour for s in stacks),
        sum(s.count*catalog.military.units[s.unit].fuel_per_hour for s in stacks),
        sum(s.count*catalog.military.units[s.unit].cargo*1000 for s in stacks))


def consume_return(catalog: Catalog, raid: Raid) -> None:
    plan = decode_plan(raid)
    raid.supplies = consume_carried(carried_state(catalog,raid),raid.supplies,sum(plan.durations_us[plan.turn_index:]))


def fight(db: Session, world: World, city: City, catalog: Catalog, raid: Raid) -> None:
    from app.diplomacy.reinforcement_defense import prepare_defenders
    support = prepare_defenders(db, world, city, catalog, raid.due_us)
    if support:
        from app.diplomacy.reinforcement_raid_combat import fight as supported_fight
        supported_fight(db, world, city, catalog, raid, support)
        return
    from app.diplomacy.reinforcements import require_defense_integration
    require_defense_integration(db, world, catalog, city, raid.due_us)
    from app.npc.raid_service import finish
    assert catalog.npc is not None and catalog.npc.raids is not None and catalog.military is not None
    plan = decode_plan(raid)
    raid.supplies = consume_carried(carried_state(catalog,raid),raid.supplies,sum(plan.durations_us[:plan.turn_index]))
    state = load_state(db,world,city,catalog)
    assert state.plan is not None and state.time_us==raid.changed_us
    army = garrison(db,city)
    military = effective_catalog(catalog.military,state)
    plots = list(db.scalars(select(Plot).where(Plot.world_id==world.id,Plot.city_id==city.id)))
    defenders = tuple(Stack("unit:"+s.unit,s.unit,s.count,s.wound_milli) for s in db.scalars(select(UnitStack).where(
        UnitStack.world_id==world.id,UnitStack.army_id==army.id,UnitStack.count>0).order_by(UnitStack.unit)))
    defenders += defense_stacks(plots,military)
    attacker = Side(stacks_adapter.validate_json(canonical(raid.units),strict=True))
    from app.commanders.combat import attack as commander_attack
    defender = Side(defenders,morale=state.morale,supply_permille=state.plan.military_supply_permille,
                    commander_attack_permille=commander_attack(db,world,city,catalog,army.id,raid.changed_us),
                    faction=catalog.faction_profile(state.faction).combat())
    battle_id = uuid5(raid.id,"arrival")
    seed = int.from_bytes(hashlib.sha256(f"npc-raid-1:{world.seed}:{battle_id}".encode()).digest()[:8],"big")%2**63
    position = db.get(CityPosition,(world.id,city.id))
    assert position is not None
    environment = Environment(tile(world.seed,(position.x,position.y)).terrain,weather_at(world.seed,city.region,raid.changed_us).temperature)
    snapshot = Snapshot(1,world.catalog_id,military,seed,environment,attacker,defender,"defender",army.name,city.name,"garrison")
    result = simulate(military,attacker,defender,environment,seed)
    effects = apply_effects(db,world,city,army.id,battle_id,snapshot,result,raid.changed_us,plots,
        reward_source="npc_raid")
    raid.units = stacks_adapter.dump_python(tuple(s for s in result.attacker_survivors if s.count>0),mode="json")
    stock = carried_state(catalog,raid)
    raid.supplies,_ = fit_cargo(stock,raid.supplies,{},catalog.npc.loot_priority)
    replan_city(db,world,city,catalog)
    state = load_state(db,world,city,catalog)
    trace = Trace()
    stolen: dict[str,int] = {}
    if result.winner=="attacker":
        room = max(0,stock.cargo_milli*Q-sum(raid.supplies.values()))//Q
        for resource in catalog.npc.loot_priority:
            taken = min(room,state.stocks[resource]*catalog.npc.raids.loot_permille//(1000*Q))
            if taken:
                stolen[resource] = taken
                change_stock(state,resource,-taken*Q,"npc_raid_loss",trace)
                room -= taken
    save_state(db,world,city,catalog,state,trace,raid.id)
    raid.loot = stolen
    effects.update({"npc_kind":"raider_camp","npc_stage":raid.origin.get("stage",1),"resources_lost_milli":stolen.copy()})
    record_battle(db,world,city,army.id,battle_id,"raid",raid.changed_us,fingerprint({"raid":str(raid.id)}),snapshot,result,effects)
    raid.battle_id = battle_id
    raid.outcome = "city_breached" if result.winner=="attacker" else "held" if result.winner=="draw" else "raiders_defeated"
    replan_city(db,world,city,catalog)
    if not raid.units:
        raid.supplies = {}
        finish(db,world,city,catalog,raid)
    else:
        raid.phase = "returning"
        raid.due_us = raid.changed_us+sum(plan.durations_us[plan.turn_index:])
