"""Validated commander commands; callers hold the world lock and command receipt."""
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import Balance, City, Ledger
from app.cities.service import notify, world_clock
from app.commanders import civic_progress, engine, persistence, specials
from app.commanders.models import Commander
from app.commanders.rules import CommanderRules
from app.commanders.schemas import (
    AcquireCommander, CandidateView, ChangeCommander, CommanderView, CommandersView, CraftEquipment, SpecialCandidateView,
)
from app.content import Catalog
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import project_timeline, replan_city, settle_economy_timeline
from app.economy.persistence import load_state
from app.exploration.travel import TravelModifiers
from app.military.models import Army
from app.military.service import city_catalog, own_army, prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import CommandResult
from app.worlds.service import clock_view


def active(catalog: Catalog) -> CommanderRules:
    if catalog.commanders is None:
        raise HTTPException(409, "commanders_not_active")
    return catalog.commanders


def finish(db: Session, world: World, city: City, catalog: Catalog,
           now: datetime, identifier: UUID, kind: str) -> CommandResult:
    db.flush()
    state = replan_city(db, world, city, catalog)
    settle_economy_timeline(db, world, city, catalog, state.time_us, max_segments=1)
    clock = world_clock(db, world)
    clock.revision += 1
    notify(db, city, clock, kind, identifier)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
                         result={"commander_id": str(identifier)})


def spend(db: Session, world: World, city: City, costs: dict[str, int],
          identifier: UUID, game_us: int, reason: str) -> None:
    balances = {r: db.get(Balance, (world.id, city.id, r)) for r in costs}
    if any(row is None or row.amount < costs[r] for r, row in balances.items()):
        raise HTTPException(409, "insufficient_resources")
    for resource, amount in costs.items():
        row = balances[resource]
        assert row is not None
        row.amount -= amount
        db.add(Ledger(world_id=world.id, city_id=city.id, resource=resource, delta=-amount,
                      reason=reason, correlation_id=identifier, game_us=game_us))


def acquire(db: Session, world: World, owner: UUID, body: AcquireCommander) -> CommandResult:
    city, catalog, now = prepare(db, world, owner, body)
    rules = active(catalog)
    instant = game_time(world_clock(db, world), now)
    special_options = specials.candidates(rules, world.id, owner)
    option = next((c for c in (*engine.candidates(rules, world.id, world.seed, owner, instant), *special_options)
                   if c.identifier == body.candidate_id), None)
    if option is None:
        raise HTTPException(409, "commander_candidate_expired")
    if option in special_options:
        state = load_state(db, world, city, catalog)
        eligible_kinds = {kind for kind, camp in catalog.npc.camps.items() if not camp.cooperative} if catalog.npc else set()
        returned = specials.returned_kinds(db, world, city, state.time_us, eligible_kinds)
        if not specials.unlocked(rules.special_commanders[option.call_sign], state.researched, returned):
            raise HTTPException(409, "commander_special_locked")
    if db.get(Commander, option.identifier) is not None:
        raise HTTPException(409, "commander_already_recruited")
    count = db.scalar(select(func.count()).select_from(Commander).where(
        Commander.world_id == world.id, Commander.city_id == city.id)) or 0
    if count >= rules.roster_limit:
        raise HTTPException(409, "commander_roster_full")
    spend(db, world, city, {"credits": option.credits_milli}, option.identifier, instant, "commander_recruitment")
    db.add(Commander(id=option.identifier, world_id=world.id, city_id=city.id, account_id=owner,
        catalog_id=world.catalog_id, call_sign=option.call_sign, rarity=option.rarity,
        base_attributes=dict(option.attributes), experience=0, skills={}, equipment={},
        role=None, army_id=None, condition="ready", unavailable_until_us=0, recruited_us=instant))
    return finish(db, world, city, catalog, now, option.identifier, "commander_recruited")


def change(db: Session, world: World, owner: UUID, body: ChangeCommander) -> CommandResult:
    city, catalog, now = prepare(db, world, owner, body)
    rules = active(catalog)
    row = persistence.own(db, world, city, body.commander_id)
    persistence.require_stationed(db, row)
    state = persistence.load(row, rules)
    instant = game_time(world_clock(db, world), now)
    contents = persistence.inventory(db, city)
    try:
        if body.action == "assign":
            if body.role == "army":
                assert body.target_id is not None
                own_army(db, city, body.target_id)
            elif body.role is not None and body.target_id != city.id:
                raise HTTPException(404, "city_not_found")
            conflict_query = select(Commander.id).where(Commander.world_id == world.id, Commander.id != row.id)
            if body.role == "army":
                conflict_query = conflict_query.where(Commander.army_id == body.target_id)
            else:
                conflict_query = conflict_query.where(Commander.city_id == city.id, Commander.role == body.role)
            conflict = db.scalar(conflict_query) if body.role is not None else None
            if conflict is not None:
                raise HTTPException(409, "commander_role_occupied")
            engine.assign(state, rules, body.role, body.target_id, instant)
        elif body.action == "learn":
            assert body.skill is not None
            engine.learn(state, rules, body.skill)
        elif body.action == "equip":
            assert body.item is not None
            engine.equip(state, rules, body.item, contents)
        else:
            assert body.slot is not None
            engine.unequip(state, rules, body.slot, contents)
    except ValueError as exc:
        raise HTTPException(409, "commander_action_unavailable") from exc
    persistence.save(row, state, rules)
    persistence.save_inventory(db, city, rules, contents, reason=body.action,
        correlation_id=uuid4(), game_us=instant)
    return finish(db, world, city, catalog, now, row.id, "commander_changed")


def craft(db: Session, world: World, owner: UUID, body: CraftEquipment) -> CommandResult:
    city, catalog, now = prepare(db, world, owner, body)
    rules = active(catalog)
    state = load_state(db, world, city, catalog)
    assert state.plan is not None
    if not any(b.kind == "workshop" and state.plan.operating_factors.get(b.number, 0) > 0 for b in state.buildings):
        raise HTTPException(409, "commander_workshop_required")
    contents = persistence.inventory(db, city)
    balances = {r: v // Q for r, v in state.stocks.items()}
    try:
        costs = engine.craft(rules, body.item, contents, balances, set(state.researched))
    except ValueError as exc:
        raise HTTPException(409, "commander_crafting_unavailable") from exc
    identifier = uuid4()
    spend(db, world, city, costs, identifier, state.time_us, "equipment_crafting")
    persistence.save_inventory(db, city, rules, contents, reason="crafting",
        correlation_id=identifier, game_us=state.time_us)
    civic_progress.crafting(db, world, city, catalog, identifier, state.time_us)
    result = finish(db, world, city, catalog, now, identifier, "equipment_crafted")
    result.result = {"item": body.item, "operation_id": str(identifier)}
    return result


def overview(db: Session, world: World, owner: UUID) -> CommandersView:
    city, catalog = city_catalog(db, world, owner)
    rules = active(catalog)
    now, clock = datetime.now(UTC), world_clock(db, world)
    state, _, trace = project_timeline(db, world, city, catalog, game_time(clock, now))
    assert state.plan is not None
    roster = list(db.scalars(select(Commander).where(Commander.world_id == world.id,
        Commander.city_id == city.id, Commander.account_id == owner).order_by(Commander.recruited_us, Commander.id)))
    armies = {a.id: a for a in db.scalars(select(Army).where(Army.world_id == world.id, Army.city_id == city.id))}
    views = []
    for row in roster:
        projected = trace.commander_progress.get(row.id) or persistence.load(row, rules)
        engine.recover(projected, rules, state.time_us)
        views.append(CommanderView(id=row.id, call_sign=row.call_sign, rarity=row.rarity,
            level=engine.level(projected, rules), experience=projected.experience,
            skill_points=engine.level(projected, rules) - 1 - sum(projected.skills.values()),
            attributes=engine.attributes(projected, rules), skills=projected.skills,
            equipment=projected.equipment, role=projected.role, target_id=projected.target,
            condition=projected.condition, unavailable_until_us=projected.unavailable_until_us,
            editable=row.army_id is None or armies[row.army_id].status == "stationed",
            army_attack_permille=engine.army_attack(projected, rules, state.time_us),
            travel_modifiers=TravelModifiers(**engine.army_travel(projected, rules, state.time_us)),
            civic_effects=engine.civic_effects(projected, rules, state.time_us)))
    recruited = {row.id for row in roster}
    options = [CandidateView(id=c.identifier, call_sign=c.call_sign, rarity=c.rarity,
        attributes=c.attributes, credits_milli=c.credits_milli, recruited=c.identifier in recruited)
        for c in engine.candidates(rules, world.id, world.seed, owner, state.time_us)]
    eligible_kinds = {kind for kind, camp in catalog.npc.camps.items() if not camp.cooperative} if catalog.npc else set()
    kinds = specials.returned_kinds(db, world, city, state.time_us, eligible_kinds) if rules.special_commanders else []
    special_views = [SpecialCandidateView(id=c.identifier, call_sign=c.call_sign, rarity=c.rarity,
        attributes=c.attributes, credits_milli=c.credits_milli, recruited=c.identifier in recruited,
        unlocked=specials.unlocked(rules.special_commanders[c.call_sign], state.researched, kinds))
        for c in specials.candidates(rules, world.id, owner)]
    return CommandersView(city_id=city.id, clock=clock_view(clock, now), simulated_us=state.time_us,
        catching_up=trace.pending_events or state.time_us < game_time(clock, now),
        rotation_ends_us=(state.time_us // (rules.rotation_hours * engine.HOUR_US) + 1) * rules.rotation_hours * engine.HOUR_US,
        rules=rules, candidates=options, commanders=views, inventory=persistence.inventory(db, city),
        balances={r: v // Q for r, v in state.stocks.items()},
        crafting_available=any(b.kind == "workshop" and state.plan.operating_factors.get(b.number, 0) > 0 for b in state.buildings),
        researched=list(state.researched), special_candidates=special_views, returned_expedition_kinds=kinds)
