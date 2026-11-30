"""Owned commander state and equipment/reward writes in the caller's world transaction."""
from typing import cast
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.commanders import engine
from app.commanders.models import Commander, CommanderReward, EquipmentLedger, EquipmentStock
from app.commanders.rules import CommanderRules, Role
from app.military.models import Army
from app.worlds.models import World


def own(db: Session, world: World, city: City, identifier: UUID) -> Commander:
    row = db.scalar(select(Commander).where(Commander.id == identifier,
        Commander.world_id == world.id, Commander.city_id == city.id,
        Commander.account_id == city.account_id, Commander.catalog_id == world.catalog_id))
    if row is None:
        raise HTTPException(404, "commander_not_found")
    return row


def assigned(db: Session, world: World, city: City, army_id: UUID) -> Commander | None:
    return db.scalar(select(Commander).where(Commander.world_id == world.id,
        Commander.city_id == city.id, Commander.account_id == city.account_id,
        Commander.catalog_id == world.catalog_id, Commander.role == "army", Commander.army_id == army_id))


def load(row: Commander, rules: CommanderRules) -> engine.Commander:
    state = engine.Commander(row.id, row.rarity, dict(row.base_attributes), row.experience,
        dict(row.skills), dict(row.equipment), cast(Role | None, row.role),
        row.army_id if row.role == "army" else row.city_id if row.role else None,
        row.unavailable_until_us, row.condition)
    engine.validate(state, rules)
    return state


def save(row: Commander, state: engine.Commander, rules: CommanderRules) -> None:
    engine.validate(state, rules)
    if (state.identifier != row.id or state.rarity != row.rarity
            or state.base_attributes != row.base_attributes
            or state.role in {"industry", "research"} and state.target != row.city_id):
        raise ValueError("Commander identity or city role cannot cross ownership")
    row.experience, row.skills, row.equipment = state.experience, dict(state.skills), dict(state.equipment)
    row.role, row.army_id = state.role, state.target if state.role == "army" else None
    row.condition, row.unavailable_until_us = state.condition, state.unavailable_until_us


def require_stationed(db: Session, row: Commander) -> None:
    if row.army_id is not None:
        army = db.get(Army, row.army_id)
        if (army is None or army.world_id != row.world_id or army.city_id != row.city_id
                or army.account_id != row.account_id):
            raise RuntimeError("Commander assignment ownership mismatch")
        if army.status != "stationed":
            raise HTTPException(409, "commander_army_deployed")


def inventory(db: Session, city: City) -> dict[str, int]:
    return {row.item: row.count for row in db.scalars(select(EquipmentStock).where(
        EquipmentStock.world_id == city.world_id, EquipmentStock.city_id == city.id,
        EquipmentStock.account_id == city.account_id).order_by(EquipmentStock.item))}


def save_inventory(db: Session, city: City, rules: CommanderRules, contents: dict[str, int],
                   *, reason: str, correlation_id: UUID, game_us: int) -> None:
    engine.validate_inventory(contents, rules)
    if (type(game_us) is not int or game_us < 0 or not reason or len(reason) > 32
            or not isinstance(correlation_id, UUID)):
        raise ValueError("Invalid equipment ledger context")
    previous = inventory(db, city)
    for item in sorted(set(contents) | set(previous)):
        before, after = previous.get(item, 0), contents.get(item, 0)
        if before == after:
            continue
        row = db.get(EquipmentStock, (city.world_id, city.id, item))
        if row is None:
            row = EquipmentStock(world_id=city.world_id, city_id=city.id,
                                 account_id=city.account_id, item=item, count=after)
            db.add(row)
            db.flush()
        else:
            row.count = after
        db.add(EquipmentLedger(world_id=city.world_id, city_id=city.id, item=item,
            delta=after - before, reason=reason, correlation_id=correlation_id, game_us=game_us))


def award(db: Session, row: Commander, rules: CommanderRules, *, event_id: UUID,
          source: str, base_xp: int, game_us: int) -> int:
    """Validated action consumers supply source/XP, never a player request body."""
    if not source or len(source) > 80 or type(game_us) is not int or game_us < row.recruited_us:
        raise ValueError("Invalid commander action reward")
    prior = db.get(CommanderReward, (row.world_id, row.id, event_id))
    if prior is not None:
        return 0
    day_start = game_us // (24 * engine.HOUR_US) * (24 * engine.HOUR_US)
    repetitions = db.scalar(select(func.count()).select_from(CommanderReward).where(
        CommanderReward.world_id == row.world_id, CommanderReward.commander_id == row.id,
        CommanderReward.source == source, CommanderReward.game_us >= day_start,
        CommanderReward.game_us <= game_us)) or 0
    state = load(row, rules)
    gained = engine.reward(state, rules, base_xp, repetitions)
    save(row, state, rules)
    db.add(CommanderReward(world_id=row.world_id, commander_id=row.id, event_id=event_id,
        source=source, game_us=game_us, experience=gained,
        details={"base_xp": base_xp, "previous_rewards": repetitions}))
    db.flush()
    return gained
