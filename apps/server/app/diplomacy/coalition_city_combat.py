"""Actual authorized city arrival with separate owned defensive armies."""
from dataclasses import replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City, Plot
from app.combat.coalition import ALGORITHM, Formation, simulate
from app.combat.coalition_effects import apply_formation_effects
from app.combat.coalition_snapshot import CoalitionSnapshot
from app.combat.engine import Environment, Side, Stack
from app.combat.service import defense_stacks, effective_catalog
from app.commanders.combat import attack as commander_attack
from app.commanders.custody import prepare_formation
from app.content import Catalog
from app.diplomacy.attack_models import CityAttack
from app.diplomacy.coalition_city_records import battle_id, record, seed_for
from app.diplomacy.reinforcement_defense import Defender
from app.diplomacy.reinforcements import return_home
from app.economy.engine import INVENTORY_DENOMINATOR as Q, Trace, change_stock
from app.economy.kernel import replan_city
from app.economy.persistence import load_state, save_state
from app.exploration.geography import tile
from app.exploration.mission_queue import decode, destroy
from app.exploration.mission_stock import refresh_rates, save_stock, stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.provisions import Provisions
from app.military.models import Army, UnitStack
from app.military.persistence import garrison
from app.weather.engine import weather_at
from app.worlds.models import World


def arrive(db: Session, world: World, city: City, catalog: Catalog, army: Army,
           mission: Mission, stock: Provisions, support: tuple[Defender, ...]) -> int:
    assert catalog.city_combat is not None and catalog.military is not None and catalog.npc is not None
    order = db.get(CityAttack, (world.id, mission.id))
    if order is None or order.settled_us is not None or not support:
        raise RuntimeError('Coalition city requires its once-only actual arrival')
    host = db.get(City, order.target_city_id)
    assert host is not None
    at = mission.settled_us
    astate, hstate = load_state(db, world, city, catalog), load_state(db, world, host, catalog)
    if astate.time_us != at or hstate.time_us != at or hstate.plan is None:
        raise RuntimeError('Coalition city skipped owner economy preparation')
    military = effective_catalog(catalog.military, hstate)
    garrison_army = garrison(db, host)
    plots = list(db.scalars(select(Plot).where(Plot.world_id == world.id, Plot.city_id == host.id)))
    def troops(identifier: UUID) -> tuple[Stack, ...]:
        return tuple(Stack('unit:'+s.unit, s.unit, s.count, s.wound_milli) for s in db.scalars(select(UnitStack).where(
            UnitStack.world_id == world.id, UnitStack.army_id == identifier, UnitStack.count > 0).order_by(UnitStack.unit)))
    supplied = (not stock.food_rate or mission.supplies['food'] > 0) and (not stock.fuel_rate or mission.supplies['fuel'] > 0)
    attacker = Formation(army.id, city.id, city.account_id, Side(troops(army.id), morale=astate.morale,
        supply_permille=1000 if supplied else 250,
        commander_attack_permille=commander_attack(db, world, city, catalog, army.id, at),
        faction=catalog.faction_profile(astate.faction).combat()))
    defender = Formation(garrison_army.id, host.id, host.account_id,
        Side(troops(garrison_army.id)+defense_stacks(plots, military), morale=hstate.morale,
            supply_permille=hstate.plan.military_supply_permille,
            commander_attack_permille=commander_attack(db, world, host, catalog, garrison_army.id, at),
            faction=catalog.faction_profile(hstate.faction).combat()))
    position = db.get(CityPosition, (world.id, host.id))
    assert position is not None
    snapshot = CoalitionSnapshot(2, ALGORITHM, world.catalog_id, military, seed_for(world, mission),
        Environment(tile(world.seed, (position.x, position.y)).terrain, weather_at(world.seed, host.region, at).temperature),
        (attacker,), (defender, *(p.formation for p in support)), garrison_army.id)
    result = simulate(military, snapshot.attackers, snapshot.defenders, snapshot.environment, snapshot.seed)
    owners = {army.id:city, garrison_army.id:host, **{p.army.id:p.city for p in support}}
    effects = {f.army_id:apply_formation_effects(db, world, owners[f.army_id], f.army_id, battle_id(mission.id, f.army_id),
        replace(snapshot, source_army_id=f.army_id), result, at, plots if f.army_id == garrison_army.id else [],
        reward_source='pvp_city') for f in (*snapshot.attackers, *snapshot.defenders)}
    # All actual survivor rows must be applied before deciding any custodian.
    for f in (*snapshot.attackers, *snapshot.defenders):
        prepare_formation(db, world, owners[f.army_id], catalog, battle_id(mission.id, f.army_id),
            snapshot, result, f.army_id, at, effects[f.army_id])
    survivors = refresh_rates(db, world, catalog, mission, stock)
    replan_city(db, world, city, catalog)
    replan_city(db, world, host, catalog)
    stolen: dict[str, int] = {}
    if result.winner == 'attacker':
        victim = load_state(db, world, host, catalog)
        assert victim.plan is not None
        protected = max(0, victim.plan.food_need*victim.reserve_hours*victim.speed*Q-victim.plan.buffers['food'].remaining)
        from app.commanders.loot_persistence import carried_bulk
        room = max(0, stock.cargo_milli*Q-sum(mission.supplies.values())-carried_bulk(mission, catalog)*Q)//Q
        trace = Trace()
        for resource in catalog.npc.loot_priority:
            available = max(0, victim.stocks[resource]-(protected if resource == 'food' else 0))//Q
            taken = min(room, available, victim.stocks[resource]*catalog.city_combat.loot_permille//(1000*Q))
            if taken:
                stolen[resource] = taken
                change_stock(victim, resource, -taken*Q, 'pvp_city_loss', trace)
                room -= taken
        save_state(db, world, host, catalog, victim, trace, mission.id)
        mission.loot = stolen
    for own, effect in effects.items():
        effect['resources_lost_milli'] = stolen.copy() if own == garrison_army.id else {}
        effect['loot_collected_milli'] = stolen.copy() if own == army.id else {}
    # Native receipt triggers still see the unresolved arrival/open stations.
    record(db, world, mission, snapshot, result, effects)
    order.attacker_battle_id, order.defender_battle_id = battle_id(mission.id, army.id), battle_id(mission.id, garrison_army.id)
    order.settled_us, order.outcome = at, 'battle'
    mission.battle_id = order.attacker_battle_id
    mission.outcome = ('city_attack_victory' if result.winner == 'attacker' else
        'city_attack_draw' if result.winner == 'draw' else 'city_attack_defeat')
    outcomes = {f.initial.army_id:f for f in result.defenders}
    for p in support:
        plan = decode(p.mission)
        carried = stock_state(p.mission, plan)
        count = refresh_rates(db, world, catalog, p.mission, carried)
        if not count:
            destroy(db, world, p.city, catalog, p.army, p.mission, carried)
        elif outcomes[p.army.id].withdrawn:
            return_home(db, world, catalog, p.mission, plan, carried, 'retreated')
        save_stock(p.mission, carried)
        replan_city(db, world, p.city, catalog)
    replan_city(db, world, host, catalog)
    db.flush()
    return survivors
