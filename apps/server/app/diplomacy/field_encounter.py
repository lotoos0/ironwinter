"""One actual co-located PvP field battle, effects, cargo and owned custody."""
import hashlib
from uuid import uuid5

from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, world_clock
from app.combat.engine import Environment, simulate
from app.diplomacy.field_formations import formation
from app.combat.recording import record_battle
from app.combat.service import apply_effects
from app.combat.snapshot import Snapshot, fingerprint
from app.commanders.loot_persistence import carried_bulk
from app.content import Catalog
from app.diplomacy.interception_battles import InterceptionBattle
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import replan_city
from app.economy.persistence import load_state
from app.exploration.geography import circle, region, tile
from app.exploration.mission_queue import decode, destroy
from app.exploration.mission_stock import attrition, current_vision, refresh_rates, save_stock, stock_state
from app.exploration.missions import Mission
from app.exploration.provisions import Provisions, consume_carried
from app.exploration.recall import turn_home
from app.exploration.service import observe
from app.military.models import Army
from app.weather.engine import weather_at
from app.worlds.models import World


def retreat(db: Session, world: World, city: City, catalog: Catalog, mission: Mission, stock: Provisions,
            *, outcome: str = 'interception_defeat') -> None:
    if mission.kind == 'city_attack':
        from app.diplomacy.attack_arrival import close
        close(db, world, mission, 'blocked')
    if mission.kind == 'intercept':
        from app.diplomacy.patrols import close as close_patrol
        close_patrol(db, world, catalog, mission, 'interrupted')
    if mission.kind == 'reinforce':
        from app.diplomacy.reinforcements import close as close_reinforcement
        close_reinforcement(db, world, catalog, mission, 'retreated')
    from app.logistics.supply_arrival import close as close_supply
    close_supply(db, world, mission, 'missed')
    from app.market.shipments import undelivered
    undelivered(db, world, city, mission)
    plan = turn_home(db, world, catalog, mission, decode(mission), mission.settled_us,
        outcome=outcome)
    from app.logistics.disruption import clear
    clear(mission)
    mission.status = 'returning'
    mission.due_us = mission.settled_us + (plan.durations_us[0]*(2 if stock.slow else 1) if plan.durations_us else 0)


def resolve(db: Session, world: World, city: City, catalog: Catalog, mission: Mission,
            target: Mission, stock: Provisions, *, target_stock: Provisions | None = None) -> bool:
    """Caller has validated fresh co-location/legality and both city economies.

    False means the visible target died from actual carried-supply attrition,
    rather than granting an invented battle/victory. Commit/rollback is external.
    """
    assert catalog.military is not None and catalog.npc is not None
    if target.kind == 'reinforce':
        # A direct field interception targets this actual owned army, not the
        # recipient's garrison or other providers at its destination. Preserve
        # native acceptance even when intercepting its physical return route.
        from app.diplomacy.reinforcements import owned as owned_reinforcement
        owned_reinforcement(db, world, catalog, target)
    from app.diplomacy.patrols import close, owned, return_home
    order, _ = owned(db, world, catalog, mission)
    other, army, defenders = db.get(City, target.city_id), db.get(Army, mission.army_id), db.get(Army, target.army_id)
    assert other is not None and army is not None and defenders is not None
    at = mission.settled_us
    astate, dstate = load_state(db, world, city, catalog), load_state(db, world, other, catalog)
    if astate.time_us != at or dstate.time_us != at:
        raise RuntimeError('Field battle skipped an owned economy boundary')
    tplan = decode(target)
    tstock = target_stock if target_stock is not None else stock_state(target, tplan)
    if at > target.settled_us:
        target.supplies = consume_carried(tstock, target.supplies, at-target.settled_us)
    target.settled_us = at
    if not attrition(db, world, other, catalog, target, tstock):
        destroy(db, world, other, catalog, defenders, target, tstock)
        save_stock(target, tstock)
        clock = world_clock(db, world)
        clock.revision += 1
        if target.kind == 'city_attack':
            from app.diplomacy.attack_arrival import finalize
            finalize(db, world, catalog, target, clock.revision)
        notify(db, other, clock, 'mission_completed', target.id)
        db.flush()
        return False
    replan_city(db, world, other, catalog)
    from app.diplomacy.escort_defense import defenders as admitted
    from app.diplomacy.field_formations import apply_field_effects, escorted_battle, report_id
    from app.diplomacy.field_reports import bind_reports, write_reports
    from app.commanders.custody import prepare, record
    support = []
    for owner, trip in admitted(db, world, catalog, city, target, at):
        unit = db.get(Army, trip.army_id)
        assert unit is not None
        carried = stock_state(trip, decode(trip))
        trip.supplies = consume_carried(carried, trip.supplies, at - trip.settled_us)
        trip.settled_us = at
        if not attrition(db, world, owner, catalog, trip, carried):
            destroy(db, world, owner, catalog, unit, trip, carried)
            save_stock(trip, carried)
            replan_city(db, world, owner, catalog)
            clock = world_clock(db, world)
            clock.revision += 1
            notify(db, owner, clock, 'mission_completed', trip.id)
            continue
        replan_city(db, world, owner, catalog)
        support.append((owner, trip, unit, carried))
    attacker = formation(db, world, catalog, city, mission, stock, at)
    defender = formation(db, world, catalog, other, target, tstock, at)
    point = (order.x, order.y)
    seed = int.from_bytes(hashlib.sha256(f'interception-1:{world.seed}:{mission.id}'.encode()).digest()[:8], 'big') % 2**63
    environment = Environment(tile(world.seed, point).terrain, weather_at(world.seed, region(point), at).temperature)
    if support:
        shared, combined = escorted_battle(world, catalog, seed, environment, attacker, defender,
            tuple(formation(db, world, catalog, owner, trip, carried, at) for owner, trip, _, carried in support))
        effects = apply_field_effects(db, world, catalog, mission.id, shared, combined, at)
        abid, dbid = report_id(mission.id, army.id), report_id(mission.id, defenders.id)
        aeffects, deffects = effects[army.id], effects[defenders.id]
        winner = combined.winner
    else:
        abid, dbid = uuid5(mission.id, 'field-attacker'), uuid5(mission.id, 'field-defender')
        asnapshot = Snapshot(1, world.catalog_id, catalog.military, seed, environment, attacker.side, defender.side,
            'attacker', army.name, city.name, 'field')
        dsnapshot = Snapshot(1, world.catalog_id, catalog.military, seed, environment, attacker.side, defender.side,
            'defender', defenders.name, other.name, 'field')
        result = simulate(catalog.military, attacker.side, defender.side, environment, seed)
        aeffects = apply_effects(db, world, city, army.id, abid, asnapshot, result, at, [], reward_source='pvp_field')
        deffects = apply_effects(db, world, other, defenders.id, dbid, dsnapshot, result, at, [], reward_source='pvp_field')
        prepare(db, world, city, catalog, abid, asnapshot, result, at, aeffects, reward_source='pvp_field')
        prepare(db, world, other, catalog, dbid, dsnapshot, result, at, deffects, reward_source='pvp_field')
        winner = result.winner
    alive = refresh_rates(db, world, catalog, mission, stock)
    stolen: dict[str, int] = {}
    if winner == 'attacker' and alive:
        room = max(0, stock.cargo_milli*Q-sum(mission.supplies.values())
            -(sum(mission.loot.values())+carried_bulk(mission, catalog))*Q)//Q
        remaining = dict(target.loot)
        for resource in catalog.npc.loot_priority:
            taken = min(room, remaining.get(resource, 0))
            if taken:
                stolen[resource] = taken
                remaining[resource] -= taken
                room -= taken
        target.loot = {r: v for r, v in remaining.items() if v}
        mission.loot = {r: mission.loot.get(r, 0)+stolen.get(r, 0) for r in set(mission.loot) | set(stolen)}
        mission.cargo_reason = 'interception_loot'
    aeffects['loot_collected_milli'], deffects['resources_lost_milli'] = stolen, stolen.copy()
    target_alive = refresh_rates(db, world, catalog, target, tstock)
    if support:
        reports = write_reports(db, world, mission.id, at, shared, combined, effects)
    else:
        request_hash = fingerprint({'interceptor': str(mission.id), 'target': str(target.id), 'at_us': at})
        abattle = record_battle(db, world, city, army.id, abid, 'pvp', at, request_hash, asnapshot, result, aeffects)
        dbattle = record_battle(db, world, other, defenders.id, dbid, 'pvp', at, request_hash, dsnapshot, result, deffects)
    clock = world_clock(db, world)
    clock.revision += 1
    receipt = InterceptionBattle(world_id=world.id, mission_id=mission.id, catalog_id=world.catalog_id,
        city_id=city.id, account_id=city.account_id, target_city_id=other.id, target_account_id=other.account_id,
        settled_us=at, world_revision=clock.revision, attacker_battle_id=abid, defender_battle_id=dbid, loot=stolen)
    db.add(receipt)
    db.flush()
    if support:
        bind_reports(db, receipt, shared, combined, {unit.id: trip.id for _, trip, unit, _ in support})
        for report_row in reports.values():
            if 'capture' in report_row.effects.get('commander', {}):
                record(db, world, catalog, receipt, report_row, clock.revision)
    else:
        record(db, world, catalog, receipt, abattle, clock.revision)
        record(db, world, catalog, receipt, dbattle, clock.revision)
    close(db, world, catalog, mission, 'battle')
    mission.battle_id = abid
    if alive:
        return_home(db, world, catalog, mission, decode(mission), stock, 'battle')
        mission.outcome = 'interception_victory' if winner == 'attacker' else (
            'interception_draw' if winner == 'draw' else 'interception_defeat')
    else:
        destroy(db, world, city, catalog, army, mission, stock)
    if not target_alive:
        destroy(db, world, other, catalog, defenders, target, tstock)
    elif winner != 'defender':
        retreat(db, world, other, catalog, target, tstock,
            outcome='interception_draw' if winner == 'draw' else 'interception_defeat')
    if target.kind == 'city_attack':
        from app.diplomacy.attack_arrival import finalize
        finalize(db, world, catalog, target, clock.revision)
    participants = [(city, mission, stock, abid), (other, target, tstock, dbid)]
    for owner, trip, unit, carried in support:
        if not refresh_rates(db, world, catalog, trip, carried):
            destroy(db, world, owner, catalog, unit, trip, carried)
        elif not target_alive or winner != 'defender' or any(
                f.withdrawn for f in combined.defenders if f.initial.army_id == unit.id):
            retreat(db, world, owner, catalog, trip, carried,
                    outcome='interception_draw' if winner == 'draw' else 'interception_defeat')
        participants.append((owner, trip, carried, reports[unit.id].id))
    for owner, trip, carried, report in participants:
        save_stock(trip, carried)
        replan_city(db, world, owner, catalog)
        if trip.status != 'completed':
            observe(db, world, owner.account_id, circle(decode(trip).points[trip.step],
                current_vision(db, world, catalog, trip)), at)
        notify(db, owner, clock, 'battle_recorded', report)
    db.flush()
    return True
