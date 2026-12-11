"""World-ordered city battles, bounded physical loot and owned recovery receipts."""
import hashlib
from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City, Plot
from app.cities.service import notify
from app.combat.engine import Environment, Side, Stack, simulate
from app.combat.models import Battle
from app.combat.recording import record_battle
from app.combat.service import apply_effects, defense_stacks, effective_catalog
from app.combat.snapshot import Snapshot, fingerprint
from app.content import Catalog
from app.diplomacy.attack_models import CityAttack
from app.diplomacy.hostility import authorize
from app.diplomacy.protection import party
from app.diplomacy.relations import latest, state as pair_state
from app.diplomacy.targeting import visible_at
from app.economy.engine import INVENTORY_DENOMINATOR as Q, Trace, change_stock
from app.economy.kernel import replan_city
from app.economy.persistence import load_state, save_state
from app.exploration.geography import tile
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import refresh_rates
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.provisions import Provisions
from app.military.models import Army, UnitStack
from app.military.persistence import garrison
from app.weather.engine import weather_at
from app.worlds.models import World


def order_for(db: Session, world: World, mission: Mission) -> CityAttack:
    order = db.get(CityAttack, (world.id, mission.id))
    if order is None or (order.catalog_id, order.city_id, order.account_id) != (
            world.catalog_id, mission.city_id, mission.account_id):
        raise RuntimeError('City attack lost its immutable owned order')
    return order


def settle_destination(db: Session, world: World, catalog: Catalog, mission: Mission, *, max_segments: int) -> bool:
    if (mission.kind != 'city_attack' or mission.status != 'outbound' or mission.recall_requested_us is not None
            or mission.step+1 != decode(mission).turn_index):
        return False
    from app.economy.kernel import settle_economy_timeline
    order = order_for(db, world, mission)
    target = db.get(City, order.target_city_id)
    assert target is not None
    state, trace = settle_economy_timeline(db, world, target, catalog, mission.due_us, max_segments=max_segments)
    if state.time_us < mission.due_us:
        return True
    from app.diplomacy.reinforcement_economy import settle_providers
    return settle_providers(db, world, catalog, target, mission.due_us,
        max_segments=max(0, max_segments-trace.economy.segments))


def close(db: Session, world: World, mission: Mission, outcome: str) -> None:
    if mission.kind != 'city_attack':
        return
    order = order_for(db, world, mission)
    if order.settled_us is None:
        order.settled_us, order.outcome = mission.settled_us, outcome
        db.flush()


def arrive(db: Session, world: World, city: City, catalog: Catalog, army: Army,
           mission: Mission, stock: Provisions) -> int:
    assert catalog.city_combat is not None and catalog.military is not None and catalog.npc is not None
    order = order_for(db, world, mission)
    if order.settled_us is not None:
        raise RuntimeError('City attack arrival was already resolved')
    target = db.get(City, order.target_city_id)
    assert target is not None
    plan = decode(mission)
    point = plan.points[mission.step]
    position = db.get(CityPosition, (world.id, target.id))
    pair = pair_state(city.id, target.id, latest(db, world, city.id, target.id))
    authorized = authorize(party(db, world, city, catalog), party(db, world, target, catalog),
        pair.relation, mission.settled_us, phase='arrival',
        visible=position is not None and (position.x, position.y) == point
            and visible_at(db, world, city, catalog, point, mission.settled_us))
    if not authorized.allowed:
        close(db, world, mission, 'blocked')
        mission.outcome = 'city_attack_blocked'
        return refresh_rates(db, world, catalog, mission, stock)
    from app.diplomacy.reinforcement_defense import prepare_defenders
    from app.diplomacy.reinforcements import return_home
    from app.exploration.mission_stock import save_stock, stock_state
    from app.cities.service import world_clock
    from app.simulation.models import Outbox
    support = []
    for participant in prepare_defenders(db, world, target, catalog, mission.settled_us):
        relation = pair_state(city.id, participant.city.id, latest(db, world, city.id, participant.city.id))
        allowed = authorize(party(db, world, city, catalog), party(db, world, participant.city, catalog),
            relation.relation, mission.settled_us, phase='arrival', visible=True)
        if allowed.allowed:
            support.append(participant)
        else:
            # A friendly permit cannot defeat another pair's protection/treaty
            # or make the host invulnerable. Stand down and return physically.
            original = decode(participant.mission)
            carried = stock_state(participant.mission, original)
            return_home(db, world, catalog, participant.mission, original, carried, 'blocked')
            save_stock(participant.mission, carried)
            db.add(Outbox(world_id=world.id, account_id=participant.city.account_id,
                revision=world_clock(db, world).revision+1, kind='reinforcement_station_updated',
                payload={'entity_id':str(participant.mission.id)}, published=False))
    if support:
        from app.diplomacy.coalition_city_combat import arrive as coalition_arrive
        return coalition_arrive(db, world, city, catalog, army, mission, stock, tuple(support))
    from app.diplomacy.reinforcements import require_defense_integration
    require_defense_integration(db, world, catalog, target, mission.settled_us)
    astate, dstate = load_state(db, world, city, catalog), load_state(db, world, target, catalog)
    if astate.time_us != mission.settled_us or dstate.time_us != mission.settled_us or dstate.plan is None:
        raise RuntimeError('City battle skipped an owned economy boundary')
    defenders = garrison(db, target)
    plots = list(db.scalars(select(Plot).where(Plot.world_id == world.id, Plot.city_id == target.id)))
    military = effective_catalog(catalog.military, dstate)
    def troops(identifier: UUID) -> tuple[Stack, ...]:
        return tuple(Stack('unit:'+s.unit, s.unit, s.count, s.wound_milli) for s in db.scalars(
            select(UnitStack).where(UnitStack.world_id == world.id, UnitStack.army_id == identifier,
                UnitStack.count > 0).order_by(UnitStack.unit)))
    from app.commanders.combat import attack as commander_attack
    supply = 1000 if (not stock.food_rate or mission.supplies['food'] > 0) and (
        not stock.fuel_rate or mission.supplies['fuel'] > 0) else 250
    attacker = Side(troops(army.id), morale=astate.morale, supply_permille=supply,
        commander_attack_permille=commander_attack(db, world, city, catalog, army.id, mission.settled_us),
        faction=catalog.faction_profile(astate.faction).combat())
    defender = Side(troops(defenders.id)+defense_stacks(plots, military), morale=dstate.morale,
        supply_permille=dstate.plan.military_supply_permille,
        commander_attack_permille=commander_attack(db, world, target, catalog, defenders.id, mission.settled_us),
        faction=catalog.faction_profile(dstate.faction).combat())
    seed = int.from_bytes(hashlib.sha256(f'city-combat-1:{world.seed}:{mission.id}'.encode()).digest()[:8], 'big') % 2**63
    environment = Environment(tile(world.seed, point).terrain,
        weather_at(world.seed, target.region, mission.settled_us).temperature)
    asnapshot = Snapshot(1, world.catalog_id, military, seed, environment, attacker, defender,
        'attacker', army.name, city.name, 'field')
    dsnapshot = Snapshot(1, world.catalog_id, military, seed, environment, attacker, defender,
        'defender', defenders.name, target.name, 'garrison')
    result = simulate(military, attacker, defender, environment, seed)
    abid, dbid = uuid5(mission.id, 'attacker-battle'), uuid5(mission.id, 'defender-battle')
    aeffects = apply_effects(db, world, city, army.id, abid, asnapshot, result, mission.settled_us, [], reward_source='pvp_city')
    deffects = apply_effects(db, world, target, defenders.id, dbid, dsnapshot, result, mission.settled_us, plots, reward_source='pvp_city')
    if catalog.commander_capture is not None:
        from app.commanders.custody import prepare as prepare_capture
        prepare_capture(db, world, city, catalog, abid, asnapshot, result, mission.settled_us, aeffects)
        prepare_capture(db, world, target, catalog, dbid, dsnapshot, result, mission.settled_us, deffects)
    survivors = refresh_rates(db, world, catalog, mission, stock)
    replan_city(db, world, city, catalog)
    replan_city(db, world, target, catalog)
    stolen = {}
    if result.winner == 'attacker':
        victim = load_state(db, world, target, catalog)
        assert victim.plan is not None
        protected = max(0, victim.plan.food_need * victim.reserve_hours * victim.speed * Q
            - victim.plan.buffers['food'].remaining)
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
        save_state(db, world, target, catalog, victim, trace, mission.id)
        mission.loot = stolen
        aeffects['loot_collected_milli'] = stolen.copy()
        deffects['resources_lost_milli'] = stolen.copy()
    request_hash = fingerprint({'mission': str(mission.id), 'target_city': str(target.id)})
    record_battle(db, world, city, army.id, abid, 'pvp', mission.settled_us, request_hash, asnapshot, result, aeffects)
    record_battle(db, world, target, defenders.id, dbid, 'pvp', mission.settled_us, request_hash, dsnapshot, result, deffects)
    order.attacker_battle_id, order.defender_battle_id = abid, dbid
    order.settled_us, order.outcome = mission.settled_us, 'battle'
    mission.battle_id = abid
    mission.outcome = 'city_attack_victory' if result.winner == 'attacker' else 'city_attack_draw' if result.winner == 'draw' else 'city_attack_defeat'
    db.flush()
    replan_city(db, world, target, catalog)
    return survivors


def finalize(db: Session, world: World, catalog: Catalog, mission: Mission, revision: int) -> None:
    order = order_for(db, world, mission)
    if order.settled_us != mission.settled_us:
        return
    target = db.get(City, order.target_city_id)
    assert target is not None
    from app.cities.service import world_clock
    if order.defender_battle_id is not None:
        identifiers = [order.attacker_battle_id, order.defender_battle_id]
        defending_report = db.get(Battle, order.defender_battle_id)
        assert defending_report is not None
        if defending_report.snapshot.get('version') == 2:
            from app.diplomacy.coalition_city_models import CoalitionCityParticipant
            participants = list(db.scalars(select(CoalitionCityParticipant).where(
                CoalitionCityParticipant.world_id == world.id, CoalitionCityParticipant.mission_id == mission.id)))
            identifiers = [p.battle_id for p in participants]
            for p in participants:
                if p.role == 'reinforcement':
                    provider = db.get(City, p.city_id)
                    assert provider is not None
                    notify(db, provider, world_clock(db, world), 'battle_completed', p.battle_id)
        if catalog.commander_capture is not None:
            from app.commanders.custody import record as record_capture
            for identifier in identifiers:
                owned_battle = db.get(Battle, identifier)
                assert owned_battle is not None
                record_capture(db, world, catalog, order, owned_battle, revision)
        from app.diplomacy.recovery_service import record
        battle = db.get(Battle, order.defender_battle_id)
        assert battle is not None
        record(db, world, target, catalog, battle, revision)
        notify(db, target, world_clock(db, world), 'battle_recorded', battle.id)
    elif order.settled_us is not None:
        notify(db, target, world_clock(db, world), 'city_attack_resolved', mission.id)
