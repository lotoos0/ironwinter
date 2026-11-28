"""combat-1 aggregate deterministic battle resolver; no transport/database access."""
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from app.combat.rules import CombatProfile, MilitaryCatalog
from app.factions.rules import FactionCombat

HP_SCALE = 1000


@dataclass(frozen=True)
class Stack:
    identifier: str
    unit: str
    count: int
    wound_milli: int = 0


@dataclass(frozen=True)
class Side:
    stacks: tuple[Stack, ...]
    morale: int = 1000
    supply_permille: int = 1000
    commander_attack_permille: int = 1000
    faction: FactionCombat | None = None


@dataclass(frozen=True)
class Environment:
    terrain: str
    temperature: int


@dataclass(frozen=True)
class Hit:
    attacker: str
    target: str
    attack_stat: int
    counter: int
    terrain: int
    cover: int
    weather: int
    supply: int
    commander: int
    armor: int
    variance: int
    recon: int
    damage_milli: int
    faction: int | None = None


@dataclass(frozen=True)
class Round:
    phase: str
    number: int
    attacker_hits: tuple[Hit, ...]
    defender_hits: tuple[Hit, ...]
    attacker_losses: dict[str, int]
    defender_losses: dict[str, int]
    attacker_morale: int
    defender_morale: int


@dataclass
class Force:
    original: Side
    stacks: list[Stack]
    initial_hp: int
    morale: int
    damage_received: int = 0


@dataclass(frozen=True)
class BattleResult:
    algorithm: str
    military_content_hash: str
    seed: int
    environment: Environment
    attacker_initial: Side
    defender_initial: Side
    attacker_survivors: tuple[Stack, ...]
    defender_survivors: tuple[Stack, ...]
    attacker_recon: int
    defender_recon: int
    winner: str
    reason: str
    rounds: tuple[Round, ...] = field(default_factory=tuple)


def variant(seed: int, phase: str, number: int, side: str, source: str, target: str, width: int) -> int:
    material = f"combat-1:{seed}:{phase}:{number}:{side}:{source}:{target}".encode("utf-8")
    return 1000 + int.from_bytes(hashlib.sha256(material).digest()[:8], "big") % (width * 2 + 1) - width


def prepare(side: Side, profiles: Mapping[str, CombatProfile]) -> Force:
    if side.faction is not None:
        if not isinstance(side.faction, FactionCombat):
            raise ValueError("Invalid faction combat profile")
        FactionCombat.model_validate(side.faction.model_dump())
    if (not isinstance(side.stacks, tuple)
            or any(type(value) is not int for value in (side.morale, side.supply_permille, side.commander_attack_permille))
            or any(not isinstance(stack.identifier, str) or not isinstance(stack.unit, str)
                   or type(stack.count) is not int or type(stack.wound_milli) is not int for stack in side.stacks)):
        raise ValueError("Battle snapshots require integer quantities and stable string IDs")
    if (not 0 <= side.morale <= 1000 or not 0 <= side.supply_permille <= 1000
            or not 750 <= side.commander_attack_permille <= 1250 or len(side.stacks) > 64
            or len({stack.identifier for stack in side.stacks}) != len(side.stacks)
            or len({stack.unit for stack in side.stacks}) != len(side.stacks)
            or sum(stack.count for stack in side.stacks) > 1_000_000):
        raise ValueError("Invalid battle side")
    for stack in side.stacks:
        if (not stack.identifier or len(stack.identifier) > 64 or stack.unit not in profiles
                or not 1 <= stack.count <= 1_000_000
                or not 0 <= stack.wound_milli < profiles[stack.unit].hp * HP_SCALE):
            raise ValueError("Invalid battle stack")
    ordered = sorted(side.stacks, key=lambda stack: stack.identifier)
    initial_hp = sum(stack.count * profiles[stack.unit].hp * HP_SCALE - stack.wound_milli for stack in ordered)
    canonical = replace(side, stacks=tuple(ordered))
    return Force(canonical, ordered, initial_hp, side.morale)


def reconnaissance(force: Force, profiles: dict[str, CombatProfile]) -> int:
    return sum(stack.count * profiles[stack.unit].recon for stack in force.stacks)


def attacks(force: Force, enemy: Force, profiles: dict[str, CombatProfile], catalog: MilitaryCatalog,
            environment: Environment, seed: int, phase: str, number: int, side: str, recon: int) -> tuple[Hit, ...]:
    terrain = catalog.combat.terrains[environment.terrain]
    hits = []
    for source in force.stacks:
        profile = profiles[source.unit]
        if source.count == 0 or (phase == "ranged" and profile.range < 2):
            continue
        targets = [(target, profiles[target.unit], profile.target_weights[profiles[target.unit].unit_class] * target.count)
                   for target in enemy.stacks if target.count > 0
                   and getattr(profile, "siege_attack" if profiles[target.unit].unit_class == "structure"
                               else profiles[target.unit].unit_class + "_attack") > 0
                   and profile.target_weights[profiles[target.unit].unit_class] > 0]
        # Structure damage uses siege attack; keep one attack budget split across
        # weighted eligible targets instead of applying full attack to each stack.
        total_weight = sum(weight for _, _, weight in targets)
        for target, defense, weight in targets:
            attack_stat = getattr(profile, "siege_attack" if defense.unit_class == "structure" else defense.unit_class + "_attack")
            damage = attack_stat * source.count * HP_SCALE * weight // total_weight
            counter = profile.counters.get(defense.role, 1000)
            cover = terrain.incoming_by_class[defense.unit_class]
            frost = force.original.faction.frost_resistance if force.original.faction else 0
            temperature_deficit = max(0, -environment.temperature - profile.frost_resistance - frost)
            weather = max(250, 1000 - temperature_deficit * 10)
            supply = max(250, force.original.supply_permille)
            armor_bonus = enemy.original.faction.armor_permille if enemy.original.faction and defense.unit_class != "structure" else 1000
            defense_armor = (defense.armor * armor_bonus + 999) // 1000
            armor = (1000 if defense_armor == 0 else
                     max(catalog.combat.armor_floor_permille, min(1000, profile.penetration * 1000 // defense_armor)))
            faction_attack = force.original.faction.infantry_attack_permille if force.original.faction and profile.role == "infantry" else 1000
            variance = variant(seed, phase, number, side, source.identifier, target.identifier, catalog.combat.variance_permille)
            for modifier in (counter, terrain.attack_by_role[profile.role], cover, weather, supply,
                             force.original.commander_attack_permille, armor, variance, recon):
                damage = damage * modifier // 1000
            if faction_attack != 1000:
                damage = damage * faction_attack // 1000
            if phase == "ranged":
                damage = damage * catalog.combat.ranged_volley_permille // 1000
            hits.append(Hit(source.identifier, target.identifier, attack_stat, counter,
                            terrain.attack_by_role[profile.role], cover, weather, supply,
                            force.original.commander_attack_permille, armor, variance, recon, damage,
                            faction_attack if force.original.faction else None))
    return tuple(hits)


def apply_damage(force: Force, hits: tuple[Hit, ...], profiles: dict[str, CombatProfile]) -> dict[str, int]:
    incoming: dict[str, int] = {}
    for hit in hits:
        incoming[hit.target] = incoming.get(hit.target, 0) + hit.damage_milli
    losses = {}
    for index, stack in enumerate(force.stacks):
        hp = profiles[stack.unit].hp * HP_SCALE
        damage = min(incoming.get(stack.identifier, 0), stack.count * hp - stack.wound_milli)
        casualties = min(stack.count, (stack.wound_milli + damage) // hp)
        remaining = stack.count - casualties
        wound = (stack.wound_milli + damage) % hp if remaining else 0
        force.stacks[index] = Stack(stack.identifier, stack.unit, remaining, wound)
        force.damage_received += damage
        losses[stack.identifier] = casualties
    morale_factor = force.original.faction.morale_loss_permille if force.original.faction else 1000
    force.morale = max(0, force.original.morale - force.damage_received * 2000 * morale_factor // (max(1, force.initial_hp) * 1000))
    return losses


def outcome(attacker: Force, defender: Force, retreat: int) -> tuple[str, str] | None:
    a_alive, d_alive = any(stack.count for stack in attacker.stacks), any(stack.count for stack in defender.stacks)
    if not a_alive or not d_alive:
        return ("draw", "mutual_annihilation") if not a_alive and not d_alive else (
            "attacker" if a_alive else "defender", "annihilation")
    a_retreat, d_retreat = attacker.morale < retreat, defender.morale < retreat
    if a_retreat or d_retreat:
        return ("draw", "mutual_retreat") if a_retreat and d_retreat else (
            "defender" if a_retreat else "attacker", "retreat")
    return None


def simulate(catalog: MilitaryCatalog, attacker: Side, defender: Side, environment: Environment,
             seed: int) -> BattleResult:
    if (not isinstance(environment.terrain, str) or type(environment.temperature) is not int or type(seed) is not int
            or environment.terrain not in catalog.combat.terrains or not -100 <= environment.temperature <= 40
            or not 0 <= seed < 2**63):
        raise ValueError("Invalid battle environment/seed")
    profiles: dict[str, CombatProfile] = {**catalog.units, **catalog.defenses}
    a, d = prepare(attacker, profiles), prepare(defender, profiles)
    a_recon, d_recon = reconnaissance(a, profiles), reconnaissance(d, profiles)
    advantage = max(-100, min(100, (a_recon - d_recon) * 1000 // max(1, a_recon + d_recon)))
    rounds = []
    finished = outcome(a, d, catalog.combat.retreat_morale)
    phases = [("ranged", 0)] + [("main", number) for number in range(1, catalog.combat.maximum_rounds + 1)]
    for phase, number in phases:
        if finished:
            break
        # Both attacks read exactly the same pre-round stacks. Incoming damage is
        # applied only after both sets are computed, preventing first-side bias.
        a_hits = attacks(a, d, profiles, catalog, environment, seed, phase, number, "attacker", 1000 + advantage)
        d_hits = attacks(d, a, profiles, catalog, environment, seed, phase, number, "defender", 1000 - advantage)
        if not a_hits and not d_hits:
            if phase == "ranged":
                continue
            finished = "draw", "no_eligible_targets"
            break
        a_losses, d_losses = apply_damage(a, d_hits, profiles), apply_damage(d, a_hits, profiles)
        rounds.append(Round(phase, number, a_hits, d_hits, a_losses, d_losses, a.morale, d.morale))
        finished = outcome(a, d, catalog.combat.retreat_morale)
    winner, reason = finished or ("draw", "round_limit")
    effective_content = json.dumps(catalog.model_dump(), sort_keys=True, separators=(",", ":"))
    content_hash = hashlib.sha256(effective_content.encode("utf-8")).hexdigest()
    return BattleResult(catalog.combat.algorithm, content_hash, seed, environment, a.original, d.original,
                        tuple(a.stacks), tuple(d.stacks), a_recon, d_recon, winner, reason, tuple(rounds))
