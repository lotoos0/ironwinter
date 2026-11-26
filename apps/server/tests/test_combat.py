import copy
import random
from dataclasses import asdict
from time import perf_counter

import pytest
from pydantic import ValidationError

from app.combat.engine import Environment, Side, Stack, simulate
from app.combat.rules import MilitaryCatalog
from app.content import Catalog, catalog_id, load_catalog


def military() -> MilitaryCatalog:
    result = load_catalog("military-1").military
    assert result is not None
    return result


def simple(*, attack: int = 1, hp: int = 100, attack_range: int = 1) -> MilitaryCatalog:
    data = military().model_dump()
    data["combat"]["variance_permille"] = 0
    for name in ("frost_riflemen", "heavy_gunners"):
        unit = data["units"][name]
        unit.update(hp=hp, soft_attack=attack, hard_attack=0, air_attack=0, siege_attack=0,
                    armor=0, penetration=0, range=attack_range, recon=0, counters={})
    return MilitaryCatalog.model_validate(data)


def test_full_military_catalog_is_distinct_and_preserves_previous_world_rules() -> None:
    old = load_catalog("survival-1")
    new = load_catalog("military-1")
    assert old.military is None and new.military is not None
    assert len(new.military.units) == 29 and len(new.military.defenses) == 4
    assert len(new.buildings) == 21 and old.survival == new.survival
    assert catalog_id(old) == "2b4c81f7f656b39449df4fe4d5ee3df45816b77be50e595bf5810e5087b9953a"
    assert catalog_id(old) != catalog_id(new)
    assert {unit.faction for unit in new.military.units.values() if unit.faction} == set(old.factions)
    assert all(new.buildings[name] == definition for name, definition in old.buildings.items())


def test_replay_is_exact_and_independent_of_stack_input_order() -> None:
    catalog = military()
    a = Side((Stack("rifles", "frost_riflemen", 200), Stack("tank", "bulwark", 20)))
    d = Side((Stack("guard", "whiteguard", 100), Stack("guns", "field_howitzer", 15)))
    result = simulate(catalog, a, d, Environment("dead_cities", -45), 912)
    reordered = Side(tuple(reversed(a.stacks)))
    assert result == simulate(catalog, reordered, d, Environment("dead_cities", -45), 912)
    assert asdict(result) == asdict(simulate(catalog, a, d, Environment("dead_cities", -45), 912))
    assert len(result.military_content_hash) == 64 and result.algorithm == "combat-1"


def test_simultaneous_round_can_kill_both_sides_without_first_side_advantage() -> None:
    catalog = simple(attack=200)
    side = Side((Stack("rifles", "frost_riflemen", 1),))
    result = simulate(catalog, side, side, Environment("frozen_plains", -20), 1)
    assert result.winner == "draw" and result.reason == "mutual_annihilation"
    assert len(result.rounds) == 1
    assert result.rounds[0].attacker_losses == result.rounds[0].defender_losses == {"rifles": 1}


def test_fractional_hp_is_carried_without_rounding_to_whole_unit_losses() -> None:
    catalog = simple()
    side = Side((Stack("rifles", "frost_riflemen", 1),))
    result = simulate(catalog, side, side, Environment("frozen_plains", -20), 7)
    assert result.reason == "round_limit" and len(result.rounds) == 12
    assert result.attacker_survivors == (Stack("rifles", "frost_riflemen", 1, 12000),)
    assert result.defender_survivors == result.attacker_survivors


def test_existing_fractional_damage_can_produce_a_casualty_without_overkill_duplication() -> None:
    catalog = simple(attack=2)
    a = Side((Stack("attacker", "frost_riflemen", 1),))
    d = Side((Stack("defender", "frost_riflemen", 1, 99000),))
    result = simulate(catalog, a, d, Environment("frozen_plains", -20), 8)
    assert result.winner == "attacker"
    assert result.defender_survivors[0].count == 0 and result.defender_survivors[0].wound_milli == 0
    assert result.rounds[0].defender_losses["defender"] == 1


def test_recon_and_ranged_volley_precede_simultaneous_main_rounds() -> None:
    catalog = simple(attack=10, attack_range=2)
    side = Side((Stack("rifles", "frost_riflemen", 1),))
    result = simulate(catalog, side, side, Environment("frozen_plains", -20), 10)
    assert result.rounds[0].phase == "ranged" and result.rounds[0].number == 0
    assert result.rounds[0].attacker_hits[0].damage_milli == 5000
    assert result.rounds[1].phase == "main" and result.rounds[1].number == 1


def test_ineligible_air_targets_and_noncombat_aircraft_produce_stalemate() -> None:
    a = Side((Stack("rifles", "frost_riflemen", 100),))
    d = Side((Stack("balloon", "scout_balloon", 2),))
    result = simulate(military(), a, d, Environment("frozen_plains", -20), 11)
    assert result.winner == "draw" and result.reason == "no_eligible_targets" and not result.rounds


def test_structure_uses_siege_attack_and_counter_instead_of_soft_or_hard_attack() -> None:
    a = Side((Stack("mortar", "siege_mortar", 10),))
    d = Side((Stack("wall", "fortification", 1),))
    result = simulate(military(), a, d, Environment("frozen_plains", -20), 12)
    hit = result.rounds[0].attacker_hits[0]
    assert hit.attack_stat == 150 and hit.counter == 1300
    assert hit.armor == 650


def test_attack_budget_is_split_between_eligible_stacks_not_duplicated() -> None:
    catalog = simple(attack=100)
    a = Side((Stack("rifles", "frost_riflemen", 1),))
    d = Side((Stack("one", "frost_riflemen", 1), Stack("two", "heavy_gunners", 1)))
    result = simulate(catalog, a, d, Environment("frozen_plains", -20), 1)
    assert sum(hit.damage_milli for hit in result.rounds[0].attacker_hits) == 100000
    assert len(result.rounds[0].attacker_hits) == 2


def test_morale_retreat_occurs_before_annihilation_and_handles_mutual_retreat() -> None:
    catalog = simple(attack=40)
    side = Side((Stack("rifles", "frost_riflemen", 1),))
    result = simulate(catalog, side, side, Environment("frozen_plains", -20), 13)
    assert result.reason == "mutual_retreat" and result.winner == "draw"
    assert result.attacker_survivors[0].count == 1
    assert result.rounds[-1].attacker_morale == result.rounds[-1].defender_morale == 200


def test_supply_cold_and_armor_are_bounded_and_explained_in_report() -> None:
    a = Side((Stack("rifles", "frost_riflemen", 100),), supply_permille=0)
    d = Side((Stack("armor", "mammoth", 10),))
    result = simulate(military(), a, d, Environment("iron_mountains", -100), 14)
    hit = next(hit for row in result.rounds for hit in row.attacker_hits)
    assert hit.supply == 250 and hit.weather == 450 and hit.armor == 150 and hit.terrain == 1050
    assert 950 <= hit.variance <= 1050


def test_invalid_snapshot_or_catalog_is_rejected_before_resolution() -> None:
    catalog = military()
    side = Side((Stack("one", "frost_riflemen", 1),))
    for invalid in (Side((Stack("one", "unknown", 1),)), Side((Stack("one", "frost_riflemen", -1),)),
                    Side((Stack("one", "frost_riflemen", 1, 100000),)),
                    Side((Stack("one", "frost_riflemen", 1.5),)),
                    Side((Stack("one", "frost_riflemen", True),)),
                    Side((Stack("one", "frost_riflemen", 1), Stack("two", "frost_riflemen", 2))),
                    Side(side.stacks, commander_attack_permille=5000)):
        with pytest.raises(ValueError):
            simulate(catalog, invalid, side, Environment("frozen_plains", -20), 1)
    data = load_catalog("military-1").model_dump(exclude_unset=True)
    data["military"]["units"]["frost_riflemen"]["requires"] = {"missing_facility": 1}
    with pytest.raises(ValidationError):
        Catalog.model_validate(data)


def test_generated_battles_conserve_units_and_never_mutate_input_snapshots() -> None:
    generator = random.Random(412)
    catalog = military()
    profiles = {**catalog.units, **catalog.defenses}
    names = list(profiles)
    for example in range(75):
        sides = []
        for side in ("a", "d"):
            chosen = generator.sample(names, generator.randint(1, 15))
            sides.append(Side(tuple(Stack(side + unit, unit, generator.randint(1, 5000)) for unit in chosen),
                              supply_permille=generator.randint(0, 1000)))
        before = copy.deepcopy(sides)
        result = simulate(catalog, *sides, Environment(generator.choice(list(catalog.combat.terrains)),
                                                       generator.randint(-90, -20)), example)
        assert sides == before
        for initial, survivors, loss_field in ((sides[0], result.attacker_survivors, "attacker_losses"),
                                               (sides[1], result.defender_survivors, "defender_losses")):
            counts = {stack.identifier: stack.count for stack in initial.stacks}
            for survivor in survivors:
                losses = sum(getattr(row, loss_field)[survivor.identifier] for row in result.rounds)
                assert survivor.count + losses == counts[survivor.identifier]
                assert 0 <= survivor.wound_milli < profiles[survivor.unit].hp * 1000
        assert sum(row.phase == "main" for row in result.rounds) <= 12


def test_large_armies_are_resolved_as_stacks_without_per_unit_iteration() -> None:
    catalog = military()
    side = Side(tuple(Stack(name, name, 30000) for name in catalog.units))
    started = perf_counter()
    result = simulate(catalog, side, side, Environment("frozen_plains", -45), 15)
    elapsed = perf_counter() - started
    assert sum(stack.count for stack in side.stacks) == 870000
    assert len(result.rounds) <= 13
    hits = sum(len(row.attacker_hits) + len(row.defender_hits) for row in result.rounds)
    assert hits < 30000
    print(f"Two 870000-unit forces: {len(result.rounds)} phases, {hits} aggregate hits in {elapsed:.3f}s")
