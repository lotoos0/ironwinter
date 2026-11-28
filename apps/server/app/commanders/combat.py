"""Actual battle consumers: frozen side factor and transactional XP/wound effects."""
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.commanders import engine, persistence
from app.commanders.models import Commander, CommanderReward
from app.combat.engine import BattleResult, HP_SCALE, Stack
from app.combat.snapshot import Snapshot
from app.content import Catalog
from app.worlds.models import World


def assigned(db: Session, world: World, city: City, army_id: UUID) -> Commander | None:
    return db.scalar(select(Commander).where(Commander.world_id == world.id,
        Commander.city_id == city.id, Commander.account_id == city.account_id,
        Commander.catalog_id == world.catalog_id, Commander.role == "army", Commander.army_id == army_id))


def attack(db: Session, world: World, city: City, catalog: Catalog, army_id: UUID, game_us: int) -> int:
    if catalog.commanders is None:
        return 1000
    row = assigned(db, world, city, army_id)
    return engine.army_attack(persistence.load(row, catalog.commanders), catalog.commanders, game_us) if row else 1000


def effects(db: Session, world: World, city: City, catalog: Catalog, army_id: UUID,
            battle_id: UUID, snapshot: Snapshot, result: BattleResult,
            game_us: int, source: str) -> dict[str, Any] | None:
    rules = catalog.commanders
    if rules is None:
        return None
    row = assigned(db, world, city, army_id)
    if row is None:
        return None
    prior = db.get(CommanderReward, (world.id, row.id, battle_id))
    if prior is not None:
        return dict(prior.details["battle_effect"])
    state = persistence.load(row, rules)
    initial_side = snapshot.attacker if snapshot.source_side == "attacker" else snapshot.defender
    factor = engine.army_attack(state, rules, game_us)
    if initial_side.commander_attack_permille != factor:
        raise RuntimeError("Commander changed after battle snapshot")
    enemy_before = snapshot.defender.stacks if snapshot.source_side == "attacker" else snapshot.attacker.stacks
    enemy_after = result.defender_survivors if snapshot.source_side == "attacker" else result.attacker_survivors

    def health(stack: Stack) -> int:
        profile = snapshot.military.units.get(stack.unit) or snapshot.military.defenses[stack.unit]
        return stack.count * profile.hp * HP_SCALE - stack.wound_milli

    damage = max(0, sum(map(health, enemy_before)) - sum(map(health, enemy_after)))
    before = engine.level(state, rules)
    recorded_attributes = engine.attributes(state, rules)
    gained = persistence.award(db, row, rules, event_id=battle_id, source=source,
        base_xp=min(250, damage // (10 * HP_SCALE)), game_us=game_us)
    state = persistence.load(row, rules)
    if result.winner not in {snapshot.source_side, "draw"}:
        engine.incapacitate(state, rules, game_us)
        persistence.save(row, state, rules)
    effect = {"id": str(row.id), "call_sign": row.call_sign, "attack_permille": factor,
        "attributes": recorded_attributes, "experience_gained": gained,
        "level_before": before, "level_after": engine.level(state, rules),
        "condition": state.condition, "unavailable_until_us": state.unavailable_until_us}
    receipt = db.get(CommanderReward, (world.id, row.id, battle_id))
    assert receipt is not None
    receipt.details = {**receipt.details, "battle_effect": effect}
    return effect
