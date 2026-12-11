"""Actual NPC arrival with separately owned stationary defensive formations."""
from dataclasses import replace
from uuid import uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City, Plot
from app.combat.coalition import ALGORITHM, Formation, simulate
from app.combat.coalition_effects import apply_formation_effects
from app.combat.coalition_snapshot import CoalitionSnapshot
from app.combat.engine import Environment, Side, Stack
from app.combat.service import defense_stacks, effective_catalog
from app.commanders.combat import attack as commander_attack
from app.content import Catalog, canonical
from app.diplomacy.reinforcement_defense import Defender
from app.diplomacy.reinforcement_raid_records import battle_id, record, seed_for
from app.diplomacy.reinforcements import return_home
from app.economy.engine import INVENTORY_DENOMINATOR as Q, Trace, change_stock
from app.economy.kernel import replan_city
from app.economy.persistence import load_state, save_state
from app.exploration.geography import tile
from app.exploration.mission_queue import decode, destroy
from app.exploration.mission_stock import refresh_rates, save_stock, stock_state
from app.exploration.models import CityPosition
from app.exploration.provisions import Provisions, consume_carried, fit_cargo
from app.military.models import UnitStack
from app.military.persistence import garrison
from app.npc.raid_combat import carried_state, decode_plan
from app.npc.raids import Raid
from app.npc.service import stacks_adapter
from app.weather.engine import weather_at
from app.worlds.models import World


def fight(db: Session, world: World, city: City, catalog: Catalog, raid: Raid,
          support: tuple[Defender, ...]) -> None:
    assert catalog.npc is not None and catalog.npc.raids is not None and catalog.military is not None
    if not support or raid.battle_id is not None or raid.phase != 'outbound' or raid.changed_us != raid.due_us:
        raise RuntimeError('Supported raid requires its once-only actual arrival')
    at = raid.changed_us
    plan = decode_plan(raid)
    raid.supplies = consume_carried(carried_state(catalog, raid), raid.supplies,
        sum(plan.durations_us[:plan.turn_index]))
    state = load_state(db, world, city, catalog)
    assert state.plan is not None and state.time_us == at
    army = garrison(db, city)
    military = effective_catalog(catalog.military, state)
    plots = list(db.scalars(select(Plot).where(Plot.world_id == world.id, Plot.city_id == city.id)))
    stacks = tuple(Stack('unit:'+s.unit, s.unit, s.count, s.wound_milli) for s in db.scalars(
        select(UnitStack).where(UnitStack.world_id == world.id, UnitStack.army_id == army.id,
            UnitStack.count > 0).order_by(UnitStack.unit))) + defense_stacks(plots, military)
    host = Formation(army.id, city.id, city.account_id, Side(stacks, morale=state.morale,
        supply_permille=state.plan.military_supply_permille,
        commander_attack_permille=commander_attack(db, world, city, catalog, army.id, at),
        faction=catalog.faction_profile(state.faction).combat()))
    npc = Formation(uuid5(raid.id, 'npc-force'), uuid5(raid.id, 'npc-origin'), uuid5(raid.id, 'npc-controller'),
        Side(stacks_adapter.validate_json(canonical(raid.units), strict=True)))
    position = db.get(CityPosition, (world.id, city.id))
    assert position is not None
    environment = Environment(tile(world.seed, (position.x, position.y)).terrain,
        weather_at(world.seed, city.region, at).temperature)
    snapshot = CoalitionSnapshot(2, ALGORITHM, world.catalog_id, military, seed_for(world, raid),
        environment, (npc,), (host, *(s.formation for s in support)), army.id)
    result = simulate(military, snapshot.attackers, snapshot.defenders, environment, snapshot.seed)
    effects = {army.id: apply_formation_effects(db, world, city, army.id, battle_id(raid.id, army.id),
        snapshot, result, at, plots, reward_source='npc_raid')}
    for participant in support:
        own = participant.army.id
        effects[own] = apply_formation_effects(db, world, participant.city, own, battle_id(raid.id, own),
            replace(snapshot, source_army_id=own), result, at, [], reward_source='npc_raid')
    # Derive incoming capacity from calculated survivors without changing the
    # native arrival force before the immutable encounter trigger verifies it.
    survivors = tuple(s for s in result.attackers[0].survivors if s.count > 0)
    stock = Provisions(sum(s.count*military.units[s.unit].food_per_hour for s in survivors),
        sum(s.count*military.units[s.unit].fuel_per_hour for s in survivors),
        sum(s.count*military.units[s.unit].cargo*1000 for s in survivors))
    raid.supplies, _ = fit_cargo(stock, raid.supplies, {}, catalog.npc.loot_priority)
    replan_city(db, world, city, catalog)
    state = load_state(db, world, city, catalog)
    stolen: dict[str, int] = {}
    trace = Trace()
    if result.winner == 'attacker':
        room = max(0, stock.cargo_milli*Q-sum(raid.supplies.values()))//Q
        for resource in catalog.npc.loot_priority:
            taken = min(room, state.stocks[resource]*catalog.npc.raids.loot_permille//(1000*Q))
            if taken:
                stolen[resource] = taken
                change_stock(state, resource, -taken*Q, 'npc_raid_loss', trace)
                room -= taken
    save_state(db, world, city, catalog, state, trace, raid.id)
    for own, effect in effects.items():
        effect.update(npc_kind='raider_camp', npc_stage=raid.origin.get('stage', 1),
            resources_lost_milli=stolen.copy() if own == army.id else {})
    # Still outbound, with original incoming units and open participant windows.
    record(db, world, raid, snapshot, result, effects)
    raid.units = stacks_adapter.dump_python(survivors, mode='json')
    raid.battle_id, raid.loot = battle_id(raid.id, army.id), stolen
    raid.outcome = ('city_breached' if result.winner == 'attacker' else
        'held' if result.winner == 'draw' else 'raiders_defeated')
    outcomes = {f.initial.army_id: f for f in result.defenders}
    for participant in support:
        mission = participant.mission
        original = decode(mission)
        carried = stock_state(mission, original)
        count = refresh_rates(db, world, catalog, mission, carried)
        if not count:
            destroy(db, world, participant.city, catalog, participant.army, mission, carried)
        elif outcomes[participant.army.id].withdrawn:
            return_home(db, world, catalog, mission, original, carried, 'retreated')
        save_stock(mission, carried)
        replan_city(db, world, participant.city, catalog)
    replan_city(db, world, city, catalog)
    if survivors:
        raid.phase = 'returning'
        raid.due_us = at+sum(plan.durations_us[plan.turn_index:])
    else:
        from app.npc.raid_service import finish
        raid.supplies = {}
        finish(db, world, city, catalog, raid)
