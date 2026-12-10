"""Versioned multi-army combat; each formation retains its own modifiers/losses.

No database mutations or implicit authority: arrival services must provide legal
owned participants and persist each owner's effects in their world transaction.
The retained combat-1 engine and its serialized contracts are unchanged.
"""
import hashlib
import json
from dataclasses import dataclass, replace
from uuid import UUID

from app.combat.engine import Environment, Force, Hit, Side, Stack, apply_damage, prepare, reconnaissance
from app.combat.rules import CombatProfile, MilitaryCatalog

ALGORITHM = 'coalition-combat-1'
# Match the existing policy schema's hard maxima (100 providers x 100 orders),
# plus host. Actual admission remains subject to each world's frozen lower caps.
MAX_FORMATIONS = 10001


@dataclass(frozen=True)
class Formation:
    army_id: UUID
    city_id: UUID
    account_id: UUID
    side: Side


@dataclass(frozen=True)
class FormationState:
    army_id: UUID
    morale: int
    losses: dict[str, int]
    withdrawn: bool


@dataclass(frozen=True)
class CoalitionRound:
    phase: str
    number: int
    attacker_hits: tuple[Hit, ...]
    defender_hits: tuple[Hit, ...]
    attackers: tuple[FormationState, ...]
    defenders: tuple[FormationState, ...]
    attacker_damage_credit: dict[str, int]
    defender_damage_credit: dict[str, int]


@dataclass(frozen=True)
class FormationResult:
    initial: Formation
    survivors: tuple[Stack, ...]
    morale: int
    withdrawn: bool
    damage_dealt_milli: int


@dataclass(frozen=True)
class CoalitionResult:
    algorithm: str
    military_content_hash: str
    seed: int
    environment: Environment
    attackers: tuple[FormationResult, ...]
    defenders: tuple[FormationResult, ...]
    attacker_recon: int
    defender_recon: int
    winner: str
    reason: str
    rounds: tuple[CoalitionRound, ...]


@dataclass
class Participant:
    formation: Formation
    force: Force
    local_ids: dict[str, str]
    damage_dealt_milli: int = 0


def prepare_coalition(formations: tuple[Formation, ...], profiles: dict[str, CombatProfile]) -> list[Participant]:
    if not isinstance(formations, tuple) or not 1 <= len(formations) <= MAX_FORMATIONS:
        raise ValueError('Invalid coalition size')
    if any(not isinstance(f, Formation) or not all(isinstance(v, UUID) for v in
            (f.army_id, f.city_id, f.account_id)) or not isinstance(f.side, Side) for f in formations):
        raise ValueError('Coalition requires stable owned army/city/account identities')
    if len({f.army_id for f in formations}) != len(formations):
        raise ValueError('An army cannot participate twice')
    result = []
    for formation in sorted(formations, key=lambda f: f.army_id.int):
        force = prepare(formation.side, profiles)
        formation = replace(formation, side=force.original)
        local_ids = {f'{formation.army_id}:{s.identifier}': s.identifier for s in force.stacks}
        force.stacks = [replace(s, identifier=f'{formation.army_id}:{s.identifier}') for s in force.stacks]
        result.append(Participant(formation, force, local_ids))
    return result


def validate_parties(attackers: list[Participant], defenders: list[Participant]) -> None:
    if {p.formation.army_id for p in attackers} & {p.formation.army_id for p in defenders}:
        raise ValueError('An army cannot fight on both sides')
    # One physical city has one owner; a player cannot simultaneously fight itself.
    owners: dict[UUID, UUID] = {}
    for participant in attackers+defenders:
        f = participant.formation
        if f.city_id in owners and owners[f.city_id] != f.account_id:
            raise ValueError('Conflicting city ownership in battle')
        owners[f.city_id] = f.account_id
    if {p.formation.account_id for p in attackers} & {p.formation.account_id for p in defenders}:
        raise ValueError('An owner cannot fight on both sides')


def active(p: Participant, retreat: int) -> bool:
    return p.force.morale >= retreat and any(s.count for s in p.force.stacks)


def fire(sources: list[Participant], enemies: list[Participant], profiles: dict[str, CombatProfile],
         catalog: MilitaryCatalog, environment: Environment, seed: int, phase: str,
         number: int, side: str, recon: int) -> tuple[Hit, ...]:
    terrain, retreat = catalog.combat.terrains[environment.terrain], catalog.combat.retreat_morale
    # One combined eligibility/weight pool, but target armor remains its owner's.
    targets = [(enemy, stack, profiles[stack.unit]) for enemy in enemies if active(enemy, retreat)
        for stack in enemy.force.stacks if stack.count]
    hits = []
    for participant in sources:
        if not active(participant, retreat):
            continue
        original = participant.force.original
        faction = original.faction
        for source in participant.force.stacks:
            profile = profiles[source.unit]
            if not source.count or (phase == 'ranged' and profile.range < 2):
                continue
            eligible = [(enemy, target, defense, profile.target_weights[defense.unit_class]*target.count)
                for enemy, target, defense in targets
                if getattr(profile, 'siege_attack' if defense.unit_class == 'structure' else defense.unit_class+'_attack') > 0
                and profile.target_weights[defense.unit_class] > 0]
            weight_sum = sum(weight for _, _, _, weight in eligible)
            for enemy, target, defense, weight in eligible:
                attack_stat = getattr(profile, 'siege_attack' if defense.unit_class == 'structure' else defense.unit_class+'_attack')
                damage = attack_stat*source.count*1000*weight//weight_sum
                counter = profile.counters.get(defense.role, 1000)
                cover = terrain.incoming_by_class[defense.unit_class]
                frost = faction.frost_resistance if faction else 0
                weather = max(250, 1000-max(0, -environment.temperature-profile.frost_resistance-frost)*10)
                supply = max(250, original.supply_permille)
                target_faction = enemy.force.original.faction
                armor_bonus = target_faction.armor_permille if target_faction and defense.unit_class != 'structure' else 1000
                defense_armor = (defense.armor*armor_bonus+999)//1000
                armor = 1000 if not defense_armor else max(catalog.combat.armor_floor_permille,
                    min(1000, profile.penetration*1000//defense_armor))
                faction_attack = faction.infantry_attack_permille if faction and profile.role == 'infantry' else 1000
                material = f'{ALGORITHM}:{seed}:{phase}:{number}:{side}:{source.identifier}:{target.identifier}'.encode()
                width = catalog.combat.variance_permille
                variance = 1000+int.from_bytes(hashlib.sha256(material).digest()[:8], 'big') % (width*2+1)-width
                for modifier in (counter, terrain.attack_by_role[profile.role], cover, weather, supply,
                        original.commander_attack_permille, armor, variance, recon):
                    damage = damage*modifier//1000
                if faction_attack != 1000:
                    damage = damage*faction_attack//1000
                if phase == 'ranged':
                    damage = damage*catalog.combat.ranged_volley_permille//1000
                hits.append(Hit(source.identifier, target.identifier, attack_stat, counter,
                    terrain.attack_by_role[profile.role], cover, weather, supply, original.commander_attack_permille,
                    armor, variance, recon, damage, faction_attack if faction else None))
    return tuple(hits)


def damage(participants: list[Participant], incoming: tuple[Hit, ...], profiles: dict[str, CombatProfile],
           retreat: int) -> tuple[FormationState, ...]:
    # Partition once by native stack identity. Foreign losses never reach another
    # participant's force, wounds, initial HP or morale denominator.
    routed: dict[str, list[Hit]] = {}
    for hit in incoming:
        routed.setdefault(hit.target, []).append(hit)
    states = []
    for p in participants:
        local = tuple(hit for stack in p.force.stacks for hit in routed.get(stack.identifier, ()))
        losses = apply_damage(p.force, local, profiles)
        states.append(FormationState(p.formation.army_id, p.force.morale,
            {p.local_ids[key]: value for key, value in losses.items()},
            bool(any(s.count for s in p.force.stacks) and p.force.morale < retreat)))
    return tuple(states)


def credit_damage(targets: list[Participant], incoming: tuple[Hit, ...],
                  profiles: dict[str, CombatProfile]) -> dict[str, int]:
    """Attribute actual capped HP loss once, including deterministic integer dust.

    Reward consumers must not give every ally the entire enemy coalition's loss
    or award potential overkill as real damage. Hit records retain raw damage.
    """
    health = {s.identifier: s.count*profiles[s.unit].hp*1000-s.wound_milli
        for p in targets for s in p.force.stacks}
    grouped: dict[str, list[Hit]] = {}
    for hit in incoming:
        grouped.setdefault(hit.target, []).append(hit)
    credited: dict[str, int] = {}
    for target, hits in grouped.items():
        total = sum(hit.damage_milli for hit in hits)
        if not total:
            continue
        actual = min(total, health[target])
        portions = [(hit, actual*hit.damage_milli//total, actual*hit.damage_milli % total) for hit in hits]
        dust = actual-sum(part for _, part, _ in portions)
        # Largest remainder with stable stack identity tie-break; at most one
        # milli-HP per hit and never more than the target's actual remaining HP.
        for index, (hit, part, _) in enumerate(sorted(portions, key=lambda p: (-p[2], p[0].attacker))):
            credited[hit.attacker] = credited.get(hit.attacker, 0)+part+(1 if index < dust else 0)
    return credited


def outcome(attackers: list[Participant], defenders: list[Participant], retreat: int) -> tuple[str, str] | None:
    a_alive = any(s.count for p in attackers for s in p.force.stacks)
    d_alive = any(s.count for p in defenders for s in p.force.stacks)
    if not a_alive or not d_alive:
        return ('draw', 'mutual_annihilation') if not a_alive and not d_alive else (
            'attacker' if a_alive else 'defender', 'annihilation')
    a_active, d_active = any(active(p, retreat) for p in attackers), any(active(p, retreat) for p in defenders)
    if not a_active or not d_active:
        return ('draw', 'mutual_retreat') if not a_active and not d_active else (
            'attacker' if a_active else 'defender', 'retreat')
    return None


def validate_environment(catalog: MilitaryCatalog, environment: Environment, seed: int) -> None:
    if (not isinstance(environment, Environment) or not isinstance(environment.terrain, str)
            or type(environment.temperature) is not int or type(seed) is not int
            or environment.terrain not in catalog.combat.terrains or not -100 <= environment.temperature <= 40
            or not 0 <= seed < 2**63):
        raise ValueError('Invalid battle environment/seed')


def simulate(catalog: MilitaryCatalog, attackers: tuple[Formation, ...], defenders: tuple[Formation, ...],
             environment: Environment, seed: int) -> CoalitionResult:
    validate_environment(catalog, environment, seed)
    profiles: dict[str, CombatProfile] = {**catalog.units, **catalog.defenses}
    a, d = prepare_coalition(attackers, profiles), prepare_coalition(defenders, profiles)
    validate_parties(a, d)
    retreat = catalog.combat.retreat_morale
    a_recon = sum(reconnaissance(p.force, profiles) for p in a if active(p, retreat))
    d_recon = sum(reconnaissance(p.force, profiles) for p in d if active(p, retreat))
    advantage = max(-100, min(100, (a_recon-d_recon)*1000//max(1, a_recon+d_recon)))
    rounds = []
    finished = outcome(a, d, retreat)
    for phase, number in [('ranged', 0)]+[('main', n) for n in range(1, catalog.combat.maximum_rounds+1)]:
        if finished:
            break
        a_hits = fire(a, d, profiles, catalog, environment, seed, phase, number, 'attacker', 1000+advantage)
        d_hits = fire(d, a, profiles, catalog, environment, seed, phase, number, 'defender', 1000-advantage)
        if not a_hits and not d_hits:
            if phase == 'ranged':
                continue
            finished = 'draw', 'no_eligible_targets'
            break
        a_credit, d_credit = credit_damage(d, a_hits, profiles), credit_damage(a, d_hits, profiles)
        a_states, d_states = damage(a, d_hits, profiles, retreat), damage(d, a_hits, profiles, retreat)
        for party, credits in ((a, a_credit), (d, d_credit)):
            for participant in party:
                participant.damage_dealt_milli += sum(credits.get(key, 0) for key in participant.local_ids)
        rounds.append(CoalitionRound(phase, number, a_hits, d_hits, a_states, d_states, a_credit, d_credit))
        finished = outcome(a, d, retreat)
    def results(participants: list[Participant]) -> tuple[FormationResult, ...]:
        return tuple(FormationResult(p.formation,
            tuple(replace(s, identifier=p.local_ids[s.identifier]) for s in p.force.stacks), p.force.morale,
            bool(any(s.count for s in p.force.stacks) and p.force.morale < retreat),
            p.damage_dealt_milli) for p in participants)
    content = json.dumps(catalog.model_dump(), sort_keys=True, separators=(',', ':'))
    winner, reason = finished or ('draw', 'round_limit')
    return CoalitionResult(ALGORITHM, hashlib.sha256(content.encode()).hexdigest(), seed, environment,
        results(a), results(d), a_recon, d_recon, winner, reason, tuple(rounds))
