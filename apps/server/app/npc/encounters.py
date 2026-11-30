"""Real, owner-authorized NPC arrival battles and once-only camp rewards."""
import hashlib
from uuid import uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.engine import Environment, Side, Stack, simulate
from app.combat.recording import record_battle
from app.combat.service import apply_effects
from app.combat.snapshot import Snapshot, fingerprint
from app.content import Catalog
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import replan_city
from app.economy.persistence import load_state
from app.exploration.geography import region, tile
from app.exploration.mission_stock import refresh_rates
from app.exploration.missions import Mission
from app.exploration.provisions import Provisions
from app.military.models import Army, UnitStack
from app.npc.models import Camp
from app.npc.service import camp_stacks, stacks_adapter
from app.weather.engine import HOUR_US, weather_at
from app.worlds.models import World


def encounter(db: Session, world: World, city: City, catalog: Catalog, army: Army, mission: Mission, stock: Provisions) -> int:
    assert catalog.npc is not None and catalog.military is not None
    camp=db.get(Camp,mission.camp_id)
    if camp is None or camp.world_id!=world.id:
        raise RuntimeError("Invalid expedition target")
    if camp.phase!="active":
        mission.outcome="target_empty"
        return refresh_rates(db,world,catalog,mission,stock)
    stacks=tuple(Stack("unit:"+s.unit,s.unit,s.count,s.wound_milli) for s in db.scalars(select(UnitStack).where(
        UnitStack.world_id==world.id,UnitStack.army_id==army.id,UnitStack.count>0).order_by(UnitStack.unit)))
    state=load_state(db,world,city,catalog)
    battle_id=uuid5(mission.id,"npc-arrival")
    seed=int.from_bytes(hashlib.sha256(f"pve-1:{world.seed}:{battle_id}".encode()).digest()[:8],"big")%2**63
    point=(camp.x,camp.y)
    supply=1000 if (not stock.food_rate or mission.supplies["food"]>0) and (not stock.fuel_rate or mission.supplies["fuel"]>0) else 250
    from app.commanders.combat import attack as commander_attack
    attacker=Side(stacks,morale=state.morale,supply_permille=supply,
        commander_attack_permille=commander_attack(db,world,city,catalog,army.id,mission.settled_us),
        faction=catalog.faction_profile(state.faction).combat())
    defender=Side(camp_stacks(camp,catalog))
    environment=Environment(tile(world.seed,point).terrain,weather_at(world.seed,region(point),mission.settled_us).temperature)
    snapshot=Snapshot(1,world.catalog_id,catalog.military,seed,environment,attacker,defender,"attacker",army.name,city.name,"field")
    result=simulate(catalog.military,attacker,defender,environment,seed)
    cooperative = catalog.npc.camps[camp.kind].cooperative
    if cooperative:
        from app.npc.boss_rewards import contribute
        contribute(db,world,camp,city.account_id,catalog,defender.stacks,result.defender_survivors)
    effects=apply_effects(db,world,city,army.id,battle_id,snapshot,result,mission.settled_us,[],
        reward_source="npc:"+camp.kind)
    camp.units=stacks_adapter.dump_python(tuple(s for s in result.defender_survivors if s.count>0),mode="json")
    camp.changed_us=mission.settled_us
    survivors=refresh_rates(db,world,catalog,mission,stock)
    effects["npc_kind"],effects["npc_stage"]=camp.kind,camp.stage
    mission.outcome="victory" if result.winner=="attacker" else "draw" if result.winner=="draw" else "defeat"
    if result.winner=="attacker" and not cooperative:
        from app.commanders.loot_persistence import collect as collect_equipment, carried_bulk
        if catalog.commanders and camp.kind in catalog.commanders.expedition_loot:
            from app.commanders.loot import drops
            rolled = drops(catalog.commanders, world.seed, camp.id, camp.generation, camp.kind, camp.stage)
            effects["equipment_collected"] = collect_equipment(mission, catalog, stock, battle_id, rolled)
        room=max(0,stock.cargo_milli*Q-sum(mission.supplies.values())-carried_bulk(mission,catalog)*Q)//Q
        carried={}
        for resource in catalog.npc.loot_priority:
            taken=min(room,camp.loot.get(resource,0)+camp.salvage.get(resource,0))
            if taken:
                carried[resource]=taken
                room-=taken
        mission.loot=carried
        effects["loot_collected_milli"]=carried.copy()
    if result.winner=="attacker" or not camp.units:
        if cooperative:
            from app.npc.boss_rewards import award
            award(db,world,camp,mission.settled_us,mission.settled_us+catalog.npc.camps[camp.kind].respawn_hours*HOUR_US)
            effects["boss_reward_pending"] = True
        camp.phase="ruins"
        camp.changed_us=mission.settled_us
        camp.next_us=mission.settled_us+catalog.npc.camps[camp.kind].respawn_hours*HOUR_US
        camp.units=[]
        camp.loot={}
        camp.salvage={}
    request_hash=fingerprint({"mission":str(mission.id),"camp":str(camp.id),"generation":camp.generation})
    record_battle(db,world,city,army.id,battle_id,"pve",mission.settled_us,request_hash,snapshot,result,effects)
    mission.battle_id=battle_id
    replan_city(db,world,city,catalog)
    return survivors
