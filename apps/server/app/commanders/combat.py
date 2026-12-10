"""Actual battle consumers: frozen side factor and transactional XP/wound effects."""
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.cities.models import City
from app.commanders import engine, persistence
from app.commanders.models import CommanderReward
from app.combat.engine import BattleResult, HP_SCALE, Stack
from app.combat.snapshot import Snapshot
from app.content import Catalog
from app.worlds.models import World


def attack(db: Session, world: World, city: City, catalog: Catalog, army_id: UUID, game_us: int) -> int:
    if catalog.commanders is None:
        return 1000
    row = persistence.assigned(db, world, city, army_id)
    return engine.army_attack(persistence.load(row, catalog.commanders), catalog.commanders, game_us) if row else 1000


def effects(db: Session, world: World, city: City, catalog: Catalog, army_id: UUID,
            battle_id: UUID, snapshot: Snapshot, result: BattleResult,
            game_us: int, source: str) -> dict[str, Any] | None:
    if catalog.commanders is None:
        return None
    initial_side = snapshot.attacker if snapshot.source_side == 'attacker' else snapshot.defender
    enemy_before = snapshot.defender.stacks if snapshot.source_side == 'attacker' else snapshot.attacker.stacks
    enemy_after = result.defender_survivors if snapshot.source_side == 'attacker' else result.attacker_survivors

    def health(stack: Stack) -> int:
        profile = snapshot.military.units.get(stack.unit) or snapshot.military.defenses[stack.unit]
        return stack.count*profile.hp*HP_SCALE-stack.wound_milli

    damage = max(0, sum(map(health, enemy_before))-sum(map(health, enemy_after)))
    return contribution(db, world, city, catalog, army_id, battle_id, initial_side.commander_attack_permille,
        damage, result.winner not in {snapshot.source_side, 'draw'}, game_us, source)


def contribution(db: Session, world: World, city: City, catalog: Catalog, army_id: UUID,
                 battle_id: UUID, attack_factor: int, damage_milli: int, defeated: bool,
                 game_us: int, source: str) -> dict[str, Any] | None:
    """Event consumers supply actual credited damage; no player-selected XP."""
    if (type(damage_milli) is not int or damage_milli < 0 or type(defeated) is not bool
            or type(attack_factor) is not int or not 750 <= attack_factor <= 1250):
        raise ValueError('Invalid owned commander battle contribution')
    rules = catalog.commanders
    if rules is None:
        return None
    row = persistence.assigned(db, world, city, army_id)
    if row is None:
        return None
    prior = db.get(CommanderReward, (world.id, row.id, battle_id))
    if prior is not None:
        return dict(prior.details["battle_effect"])
    state = persistence.load(row, rules)
    factor = engine.army_attack(state, rules, game_us)
    if attack_factor != factor:
        raise RuntimeError("Commander changed after battle snapshot")
    before = engine.level(state, rules)
    recorded_attributes = engine.attributes(state, rules)
    gained = persistence.award(db, row, rules, event_id=battle_id, source=source,
        base_xp=min(250, damage_milli // (10 * HP_SCALE)), game_us=game_us)
    state = persistence.load(row, rules)
    if defeated:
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
