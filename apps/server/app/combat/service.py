"""Recorded battles and atomic effects; external hostile dispatch arrives in M4/M7."""
import hashlib
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid5

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.admin.service import audit, development_world
from app.cities.models import City, Plot
from app.cities.service import notify, own_city, settle_command, world_clock
from app.combat.engine import BattleResult, Environment, HP_SCALE, Side, Stack, simulate
from app.combat.models import Battle, BattleRound
from app.combat.rules import MilitaryCatalog
from app.combat.schemas import BattleDetail, BattleEffects, BattleSummary, ReplayView, SkirmishCommand
from app.combat.recording import record_battle
from app.combat.snapshot import (
    Snapshot, fingerprint, restore_result, restore_snapshot, result_adapter,
)
from app.content import canonical
from app.economy.engine import FACTOR, State, ceil_div
from app.economy.kernel import replan_city
from app.economy.persistence import load_state
from app.military.models import UnitLedger, UnitStack
from app.military.service import own_army
from app.worlds.models import World
from app.worlds.schemas import CommandResult
from app.worlds.service import clock_view, world_catalog
from app.weather.engine import weather_at


def building_hp(plot: Plot, military: MilitaryCatalog) -> int:
    assert plot.building is not None
    effective = max(0, plot.condition * FACTOR - plot.combat_residual)
    return military.defenses[plot.building].hp * plot.level * effective // FACTOR


def defense_stacks(plots: list[Plot], military: MilitaryCatalog) -> tuple[Stack, ...]:
    result = []
    for name, profile in sorted(military.defenses.items()):
        health = sum(building_hp(plot, military) for plot in plots if plot.building == name)
        if health:
            count = ceil_div(health, profile.hp * HP_SCALE)
            result.append(Stack("defense:" + name, name, count, count * profile.hp * HP_SCALE - health))
    return tuple(result)


def effective_catalog(military: MilitaryCatalog, state: State) -> MilitaryCatalog:
    assert state.plan is not None
    data = military.model_dump()
    for name in military.defenses:
        buildings = [b for b in state.buildings if b.kind == name]
        profile = military.defenses[name]
        hp = sum(profile.hp * b.level * max(0, b.condition * FACTOR - b.combat_residual) // FACTOR for b in buildings)
        equivalent = ceil_div(hp, profile.hp * HP_SCALE) if hp else 0
        factor = min(FACTOR, sum(b.level * state.plan.operating_factors.get(b.number, 0)
                                for b in buildings) // max(1, equivalent))
        for attack in ("soft_attack", "hard_attack", "air_attack", "siege_attack"):
            data["defenses"][name][attack] = data["defenses"][name][attack] * factor // FACTOR
    return MilitaryCatalog.model_validate(data)


def apply_effects(db: Session, world: World, city: City, army_id: UUID, battle_id: UUID,
                  snapshot: Snapshot, result: BattleResult, game_us: int, plots: list[Plot],
                  *, reward_source: str = "development") -> dict[str, Any]:
    initial = snapshot.attacker if snapshot.source_side == "attacker" else snapshot.defender
    survivors = result.attacker_survivors if snapshot.source_side == "attacker" else result.defender_survivors
    remaining = {stack.identifier: stack for stack in survivors}
    effects: dict[str, Any] = {"population_before": city.population, "units_lost": {}, "buildings": []}
    manpower_lost = 0
    for before in initial.stacks:
        after = remaining[before.identifier]
        if before.identifier.startswith("unit:"):
            row = db.get(UnitStack, (world.id, army_id, before.unit))
            if row is None or row.count != before.count or row.wound_milli != before.wound_milli:
                raise RuntimeError("Battle unit snapshot changed before settlement")
            lost = before.count - after.count
            if lost < 0:
                raise RuntimeError("Battle cannot create units")
            row.count, row.wound_milli = after.count, after.wound_milli
            if lost:
                manpower_lost += lost * snapshot.military.units[before.unit].manpower
                effects["units_lost"][before.unit] = lost
                db.add(UnitLedger(world_id=world.id, army_id=army_id, unit=before.unit, delta=-lost,
                                   reason="battle_casualties", correlation_id=battle_id, game_us=game_us))
        else:
            profile = snapshot.military.defenses[before.unit]
            initial_hp = before.count * profile.hp * HP_SCALE - before.wound_milli
            final_hp = after.count * profile.hp * HP_SCALE - after.wound_milli
            damage = initial_hp - final_hp
            for plot in sorted((p for p in plots if p.building == before.unit), key=lambda p: p.number):
                absorbed = min(damage, building_hp(plot, snapshot.military))
                if absorbed:
                    old_condition, old_residual = plot.condition, plot.combat_residual
                    effective = max(0, old_condition * FACTOR - old_residual
                                    - ceil_div(absorbed * FACTOR, profile.hp * plot.level))
                    plot.condition = ceil_div(effective, FACTOR)
                    plot.combat_residual = plot.condition * FACTOR - effective
                    effects["buildings"].append({"plot": plot.number, "building": before.unit,
                        "before": old_condition, "after": plot.condition,
                        "residual_before": old_residual, "residual_after": plot.combat_residual,
                        "damage_milli": absorbed})
                damage -= absorbed
    if manpower_lost > city.population:
        raise RuntimeError("Battle population loss exceeds residents")
    city.population -= manpower_lost
    effects["population_after"] = city.population
    effects["population_lost"] = manpower_lost
    from app.commanders.combat import effects as commander_effects
    commander = commander_effects(db, world, city, world_catalog(db, world), army_id,
        battle_id, snapshot, result, game_us, reward_source)
    if commander is not None:
        effects["commander"] = commander
    db.flush()
    return effects


def skirmish(db: Session, actor_id: UUID, world_id: UUID, key: UUID, body: SkirmishCommand) -> CommandResult:
    world = development_world(db, actor_id, world_id)
    catalog = world_catalog(db, world)
    if catalog.military is None:
        raise HTTPException(409, "military_not_active")
    battle_id = uuid5(world.id, "development-skirmish:" + str(actor_id) + ":" + str(key))
    request_hash = hashlib.sha256(canonical(body.model_dump(mode="json")).encode()).hexdigest()
    previous = db.get(Battle, battle_id)
    clock, now = world_clock(db, world), datetime.now(UTC)
    if previous is not None:
        if previous.request_hash != request_hash:
            raise HTTPException(409, "idempotency_conflict")
        return CommandResult(world_id=world_id, clock=clock_view(clock, now), result={"battle_id": str(battle_id)})
    city = own_city(db, world.id, actor_id)
    army = own_army(db, city, body.army_id)
    if body.include_city_defenses and army.kind != "garrison":
        raise HTTPException(409, "defenses_require_garrison")
    if settle_command(db, world, city, catalog, now):
        raise HTTPException(409, "catchup_pending")
    if body.expected_revision is not None and body.expected_revision != clock.revision:
        raise HTTPException(409, "revision_conflict")
    state = load_state(db, world, city, catalog)
    assert state.plan is not None
    military = effective_catalog(catalog.military, state)
    units = tuple(Stack("unit:" + stack.unit, stack.unit, stack.count, stack.wound_milli)
                  for stack in db.scalars(select(UnitStack).where(UnitStack.world_id == world.id,
                      UnitStack.army_id == army.id, UnitStack.count > 0).order_by(UnitStack.unit)))
    plots = list(db.scalars(select(Plot).where(Plot.world_id == world.id, Plot.city_id == city.id))) if body.include_city_defenses else []
    units += defense_stacks(plots, military)
    if not units:
        raise HTTPException(409, "army_empty")
    if any(unit.unit not in military.units for unit in body.enemy_units):
        raise HTTPException(422, "invalid_unit")
    from app.commanders.combat import attack as commander_attack
    source = Side(units, morale=state.morale, supply_permille=state.plan.military_supply_permille,
                  commander_attack_permille=commander_attack(db, world, city, catalog, army.id, state.time_us),
                  faction=catalog.faction_profile(state.faction).combat())
    enemy = Side(tuple(Stack("npc:" + unit.unit, unit.unit, unit.count) for unit in sorted(body.enemy_units, key=lambda u: u.unit)))
    attacker, defender = (source, enemy) if body.source_side == "attacker" else (enemy, source)
    seed = body.seed if body.seed is not None else int.from_bytes(hashlib.sha256(
        ("development-battle:" + str(world.seed) + ":" + str(battle_id)).encode()).digest()[:8], "big") % 2**63
    environment = Environment(body.terrain, weather_at(world.seed, city.region, state.time_us).temperature)
    snapshot = Snapshot(1, world.catalog_id, military, seed, environment, attacker, defender,
                         body.source_side, army.name, city.name, army_kind=army.kind)
    result = simulate(military, attacker, defender, environment, seed)
    effects = apply_effects(db, world, city, army.id, battle_id, snapshot, result, state.time_us, plots)
    record_battle(db,world,city,army.id,battle_id,"development",state.time_us,request_hash,snapshot,result,effects)
    replan_city(db, world, city, catalog)
    clock.revision += 1
    notify(db, city, clock, "battle_completed", battle_id)
    audit(db, actor_id, world.id, "development_skirmish", body.reason,
           {"battle_id": str(battle_id), "army_id": str(army.id), "enemy_units": [u.model_dump() for u in body.enemy_units],
            "source_side": body.source_side, "include_city_defenses": body.include_city_defenses,
            "terrain": body.terrain, "population_lost": effects["population_lost"]})
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={"battle_id": str(battle_id)})


def own_battle(db: Session, world: World, actor_id: UUID, battle_id: UUID) -> Battle:
    battle = db.scalar(select(Battle).where(Battle.id == battle_id, Battle.world_id == world.id,
                                            Battle.account_id == actor_id))
    if battle is None:
        raise HTTPException(404, "battle_not_found")
    return battle


def decoded(db: Session, battle: Battle) -> tuple[Snapshot, BattleResult]:
    snapshot = restore_snapshot(battle.snapshot, battle.snapshot_hash)
    if snapshot.catalog_id != battle.catalog_id:
        raise RuntimeError("Battle catalog integrity failure")
    rounds = list(db.scalars(select(BattleRound.payload).where(BattleRound.world_id == battle.world_id,
        BattleRound.battle_id == battle.id).order_by(BattleRound.sequence)))
    return snapshot, restore_result(battle.result, rounds, battle.effects, battle.result_hash)


def summary(battle: Battle, phase_count: int) -> BattleSummary:
    return BattleSummary(id=battle.id, army_id=battle.army_id, army_name=battle.snapshot["army_name"],
                         army_kind=battle.snapshot.get("army_kind", "garrison"),
                         city_name=battle.snapshot["city_name"], game_us=battle.game_us, kind=battle.kind,
                         source_side=battle.snapshot["source_side"], winner=battle.result["winner"], reason=battle.result["reason"],
                         rounds=phase_count, units_lost=sum(battle.effects["units_lost"].values()),
                         population_lost=battle.effects["population_lost"])


def detail(db: Session, battle: Battle) -> BattleDetail:
    snapshot, result = decoded(db, battle)
    values = summary(battle, len(result.rounds)).model_dump()
    profiles = {**snapshot.military.units, **snapshot.military.defenses}
    used = {stack.unit for stack in (*snapshot.attacker.stacks, *snapshot.defender.stacks)}
    field_encounter = False
    if battle.kind == 'pvp':
        from app.diplomacy.interception_battles import InterceptionBattle
        field_encounter = db.scalar(select(InterceptionBattle.mission_id).where(
            InterceptionBattle.world_id == battle.world_id,
            ((InterceptionBattle.attacker_battle_id == battle.id) & (InterceptionBattle.account_id == battle.account_id))
            | ((InterceptionBattle.defender_battle_id == battle.id) & (InterceptionBattle.target_account_id == battle.account_id))
        ).limit(1)) is not None
    return BattleDetail(**values, field_encounter=field_encounter, seed=str(snapshot.seed), catalog_id=battle.catalog_id,
        military_content_hash=result.military_content_hash, environment=result.environment,
        attacker_initial=result.attacker_initial, defender_initial=result.defender_initial,
        attacker_survivors=result.attacker_survivors, defender_survivors=result.defender_survivors,
        attacker_recon=result.attacker_recon, defender_recon=result.defender_recon,
        profiles={unit: profiles[unit] for unit in used}, round_details=list(result.rounds), effects=BattleEffects.model_validate(battle.effects))


def replay(db: Session, battle: Battle) -> ReplayView:
    snapshot, stored = decoded(db, battle)
    replayed = simulate(snapshot.military, snapshot.attacker, snapshot.defender, snapshot.environment, snapshot.seed)
    replay_hash = fingerprint({"result": result_adapter.dump_python(replayed, mode="json", exclude_none=True), "effects": battle.effects})
    return ReplayView(battle_id=battle.id, matches=replayed == stored and replay_hash == battle.result_hash,
                        stored_hash=battle.result_hash, replay_hash=replay_hash)
