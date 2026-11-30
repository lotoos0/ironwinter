"""Deterministic candidate, progression, assignment and recovery transitions."""
import hashlib
from dataclasses import dataclass, field
from uuid import UUID, uuid5

from app.commanders.rules import ATTRIBUTES, RARITIES, CommanderRules, Role

HOUR_US = 3_600_000_000


def roll(material: str, maximum: int) -> int:
    return int.from_bytes(hashlib.sha256(material.encode()).digest()[:8], "big") % maximum


@dataclass(frozen=True)
class Candidate:
    identifier: UUID
    rotation: int
    slot: int
    call_sign: str
    rarity: str
    attributes: dict[str, int]
    credits_milli: int


def candidates(rules: CommanderRules, world: UUID, seed: int, owner: UUID,
               game_us: int) -> tuple[Candidate, ...]:
    if type(game_us) is not int or game_us < 0 or type(seed) is not int or seed < 0:
        raise ValueError("Invalid candidate clock/seed")
    rotation = game_us // (rules.rotation_hours * HOUR_US)
    result = []
    for slot in range(rules.candidate_slots):
        material = f"{rules.algorithm}:{seed}:{owner}:{rotation}:{slot}"
        rarity_roll = roll(material + ":rarity", 1000)
        grade = 0 if rarity_roll < 650 else 1 if rarity_roll < 890 else 2 if rarity_roll < 980 else 3
        attributes = {a: 4 + 2 * grade + roll(material + ":" + a, 7) for a in ATTRIBUTES}
        result.append(Candidate(uuid5(world, material), rotation, slot,
            "candidate_" + str(roll(material + ":name", 12)), RARITIES[grade], attributes,
            (75 + grade * 50) * 1000))
    return tuple(result)


@dataclass
class Commander:
    identifier: UUID
    rarity: str
    base_attributes: dict[str, int]
    experience: int = 0
    skills: dict[str, int] = field(default_factory=dict)
    equipment: dict[str, str] = field(default_factory=dict)
    role: Role | None = None
    target: UUID | None = None
    unavailable_until_us: int = 0
    condition: str = "ready"


def level(commander: Commander, rules: CommanderRules) -> int:
    if (type(commander.experience) is not int
            or not 0 <= commander.experience <= 100 * (rules.maximum_level - 1) ** 2):
        raise ValueError("Invalid commander experience")
    return next((n - 1 for n in range(2, rules.maximum_level + 1)
                 if commander.experience < 100 * (n - 1) ** 2), rules.maximum_level)


def validate(commander: Commander, rules: CommanderRules) -> None:
    if (commander.rarity not in RARITIES or set(commander.base_attributes) != set(ATTRIBUTES)
            or any(type(v) is not int or not 1 <= v <= 100 for v in commander.base_attributes.values())
            or commander.condition not in {"ready", "wounded", "captured"}
            or type(commander.unavailable_until_us) is not int or commander.unavailable_until_us < 0
            or (commander.condition == "ready") != (commander.unavailable_until_us == 0)
            or (commander.role is None) != (commander.target is None)
            or commander.target is not None and not isinstance(commander.target, UUID)
            or commander.role not in {None, "army", "industry", "research"}
            or commander.condition != "ready" and commander.role is not None):
        raise ValueError("Invalid commander state")
    current = level(commander, rules)
    for name, rank in commander.skills.items():
        skill = rules.skills.get(name)
        if (skill is None or type(rank) is not int or not 1 <= rank <= skill.maximum_rank
                or current < skill.required_level):
            raise ValueError("Invalid learned skill")
    if sum(commander.skills.values()) > current - 1:
        raise ValueError("Overspent commander skill points")
    for slot, name in commander.equipment.items():
        item = rules.equipment.get(name)
        if item is None or item.slot != slot:
            raise ValueError("Invalid equipped item")


def attributes(commander: Commander, rules: CommanderRules) -> dict[str, int]:
    validate(commander, rules)
    result = {a: min(100, value + (level(commander, rules) - 1) // 5)
              for a, value in commander.base_attributes.items()}
    for name, rank in commander.skills.items():
        skill = rules.skills[name]
        result[skill.attribute] += rank * skill.points_per_rank
    for name in commander.equipment.values():
        for attribute, value in rules.equipment[name].attributes.items():
            result[attribute] += value
    return {a: min(100, value) for a, value in result.items()}


def ready(commander: Commander, game_us: int) -> bool:
    if type(game_us) is not int or game_us < 0:
        raise ValueError("Invalid commander clock")
    return commander.condition == "ready" or game_us >= commander.unavailable_until_us


def recover(commander: Commander, rules: CommanderRules, game_us: int) -> None:
    validate(commander, rules)
    if type(game_us) is not int or game_us < 0:
        raise ValueError("Invalid commander clock")
    if commander.condition != "ready" and ready(commander, game_us):
        commander.condition = "ready"
        commander.unavailable_until_us = 0


def assign(commander: Commander, rules: CommanderRules, role: Role | None,
           target: UUID | None, game_us: int) -> None:
    if ((role is None) != (target is None)
            or target is not None and not isinstance(target, UUID)
            or role not in {None, "army", "industry", "research"}):
        raise ValueError("Commander unavailable or invalid assignment")
    recover(commander, rules, game_us)
    if not ready(commander, game_us):
        raise ValueError("Commander unavailable or invalid assignment")
    commander.role, commander.target = role, target


def learn(commander: Commander, rules: CommanderRules, name: str) -> None:
    validate(commander, rules)
    skill = rules.skills.get(name)
    if (skill is None or level(commander, rules) < skill.required_level
            or sum(commander.skills.values()) >= level(commander, rules) - 1
            or commander.skills.get(name, 0) >= skill.maximum_rank):
        raise ValueError("Skill prerequisites or points unavailable")
    commander.skills[name] = commander.skills.get(name, 0) + 1


def reward(commander: Commander, rules: CommanderRules, base_xp: int, previous_rewards: int) -> int:
    """Caller owns event receipt and per-source repetition count in the transaction."""
    validate(commander, rules)
    if (type(base_xp) is not int or not 0 <= base_xp <= 1000
            or type(previous_rewards) is not int or previous_rewards < 0):
        raise ValueError("Invalid experience reward")
    amount = base_xp // (1 + previous_rewards) if previous_rewards < 10 else 0
    awarded = min(amount, 100 * (rules.maximum_level - 1) ** 2 - commander.experience)
    awarded = max(0, awarded)
    commander.experience += awarded
    return awarded


def incapacitate(commander: Commander, rules: CommanderRules, game_us: int,
                 *, captured: bool = False) -> None:
    validate(commander, rules)
    if type(game_us) is not int or game_us < 0 or type(captured) is not bool:
        raise ValueError("Invalid commander defeat")
    commander.condition = "captured" if captured else "wounded"
    commander.unavailable_until_us = game_us + (rules.release_hours if captured else rules.recovery_hours) * HOUR_US
    commander.role, commander.target = None, None


def army_attack(commander: Commander, rules: CommanderRules, game_us: int) -> int:
    validate(commander, rules)
    if not ready(commander, game_us) or commander.role != "army":
        return 1000
    values = attributes(commander, rules)
    return 1000 + min(250, 2 * values["warfare"] + values["leadership"] // 2)


def army_travel(commander: Commander, rules: CommanderRules, game_us: int) -> dict[str, int]:
    validate(commander, rules)
    values = dict.fromkeys(ATTRIBUTES, 0)
    if ready(commander, game_us) and commander.role == "army":
        values = attributes(commander, rules)
    return {"cargo_permille": 2 * values["logistics"],
        "fuel_reduction_permille": values["engineering"],
        "speed_permille": values["intelligence"],
        "vision_tiles": values["intelligence"] // 40,
        "frost_resistance": values["survival"] // 5}


def civic_effects(commander: Commander, rules: CommanderRules, game_us: int) -> dict[str, int]:
    validate(commander, rules)
    values = attributes(commander, rules)
    available = ready(commander, game_us)
    return {"industrial_output_permille": min(200, 2 * values["engineering"] + values["leadership"] // 2)
            if available and commander.role == "industry" else 0,
        "research_speed_permille": min(200, 2 * values["intelligence"] + values["engineering"] // 2)
            if available and commander.role == "research" else 0}


def validate_inventory(inventory: dict[str, int], rules: CommanderRules) -> None:
    if (not set(inventory) <= set(rules.equipment)
            or any(type(v) is not int or not 0 <= v <= 10000 for v in inventory.values())):
        raise ValueError("Invalid physical equipment inventory")


def equip(commander: Commander, rules: CommanderRules, name: str,
          inventory: dict[str, int]) -> None:
    validate(commander, rules)
    validate_inventory(inventory, rules)
    item = rules.equipment.get(name)
    if item is None or inventory.get(name, 0) < 1:
        raise ValueError("Equipment unavailable")
    previous = commander.equipment.get(item.slot)
    if previous == name:
        return
    if previous is not None and inventory.get(previous, 0) >= 10000:
        raise ValueError("Equipment return inventory is full")
    inventory[name] -= 1
    if previous is not None:
        inventory[previous] = inventory.get(previous, 0) + 1
    commander.equipment[item.slot] = name


def unequip(commander: Commander, rules: CommanderRules, slot: str,
            inventory: dict[str, int]) -> None:
    validate(commander, rules)
    validate_inventory(inventory, rules)
    previous = commander.equipment.get(slot)
    if previous is None or inventory.get(previous, 0) >= 10000:
        raise ValueError("No equipment in slot or return inventory is full")
    inventory[previous] = inventory.get(previous, 0) + 1
    del commander.equipment[slot]


def craft(rules: CommanderRules, name: str, inventory: dict[str, int],
          balances_milli: dict[str, int], researched: set[str]) -> dict[str, int]:
    """Consume exact physical resources once; caller commits ledgers and inventories."""
    validate_inventory(inventory, rules)
    item = rules.equipment.get(name)
    if (item is None or item.technology is not None and item.technology not in researched
            or inventory.get(name, 0) >= 10000):
        raise ValueError("Crafting prerequisites or inventory capacity")
    cost = {r: v * 1000 for r, v in item.cost.items()}
    if (any(type(v) is not int or v < 0 for v in balances_milli.values())
            or any(balances_milli.get(r, 0) < v for r, v in cost.items())):
        raise ValueError("Crafting requires actual resources")
    for resource, amount in cost.items():
        balances_milli[resource] -= amount
    inventory[name] = inventory.get(name, 0) + 1
    return cost
