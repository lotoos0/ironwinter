import copy
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.commanders.engine import (
    HOUR_US, Commander, army_attack, assign, attributes, candidates, craft, equip,
    incapacitate, learn, level, ready, recover, reward, unequip, validate,
)
from app.commanders.rules import ATTRIBUTES, CommanderRules


def rules():
    path = next(parent / 'game-data/commanders-v1.json' for parent in Path(__file__).resolve().parents
                if (parent / 'game-data/commanders-v1.json').is_file())
    return CommanderRules.model_validate_json(
        path.read_text())


def recruit():
    option = candidates(rules(), UUID(int=1), 46, UUID(int=2), 0)[0]
    return Commander(option.identifier, option.rarity, dict(option.attributes))


def test_candidate_rotation_is_deterministic_owned_bounded_and_not_a_reroll():
    content = rules()
    first = candidates(content, UUID(int=1), 46, UUID(int=2), 0)
    assert first == candidates(content, UUID(int=1), 46, UUID(int=2), 24 * HOUR_US - 1)
    later = candidates(content, UUID(int=1), 46, UUID(int=2), 24 * HOUR_US)
    assert not {c.identifier for c in first} & {c.identifier for c in later}
    assert first != candidates(content, UUID(int=1), 46, UUID(int=3), 0)
    assert first != candidates(content, UUID(int=3), 46, UUID(int=2), 0)
    for candidate in first + later:
        assert set(candidate.attributes) == set(ATTRIBUTES)
        assert 4 <= min(candidate.attributes.values()) <= max(candidate.attributes.values()) <= 16
        assert 75000 <= candidate.credits_milli <= 225000
    with pytest.raises(ValueError):
        candidates(content, UUID(int=1), 46, UUID(int=2), -1)


def test_level_skill_points_caps_and_diminishing_rewards():
    content, commander = rules(), recruit()
    assert level(commander, content) == 1
    with pytest.raises(ValueError):
        learn(commander, content, 'warfare_training')
    assert reward(commander, content, 100, 0) == 100
    assert level(commander, content) == 2
    before = attributes(commander, content)['warfare']
    learn(commander, content, 'warfare_training')
    assert attributes(commander, content)['warfare'] == before + 2
    with pytest.raises(ValueError):
        learn(commander, content, 'survival_training')
    assert [reward(commander, content, 100, n) for n in [1, 2, 9, 10, 999]] == [50, 33, 10, 0, 0]
    commander.experience = 100 * 49 ** 2 - 1
    assert level(commander, content) == 49
    assert reward(commander, content, 1000, 0) == 1
    assert level(commander, content) == 50
    assert reward(commander, content, 1000, 0) == 0
    commander.base_attributes = dict.fromkeys(ATTRIBUTES, 100)
    assert set(attributes(commander, content).values()) == {100}


@pytest.mark.parametrize('captured,hours', [(False, 6), (True, 24)])
def test_wounds_capture_and_release_preserve_identity_power_and_have_exact_boundaries(captured, hours):
    content, commander = rules(), recruit()
    commander.experience = 100
    learn(commander, content, 'warfare_training')
    original = copy.deepcopy(commander)
    assign(commander, content, 'army', UUID(int=4), 0)
    assert 1000 < army_attack(commander, content, 0) <= 1250
    incapacitate(commander, content, 123, captured=captured)
    until = 123 + hours * HOUR_US
    assert commander.role is None and commander.target is None
    assert not ready(commander, until - 1)
    assert army_attack(commander, content, until - 1) == 1000
    with pytest.raises(ValueError):
        assign(commander, content, 'army', UUID(int=4), until - 1)
    recover(commander, content, until - 1)
    assert commander.condition != 'ready'
    recover(commander, content, until)
    assert commander == original
    assign(commander, content, 'army', UUID(int=4), until)
    assign(commander, content, 'research', UUID(int=5), until)
    assert commander.role == 'research' and commander.target == UUID(int=5)
    assert army_attack(commander, content, until) == 1000
    assign(commander, content, None, None, until)


def test_equipment_crafting_swapping_and_unequipping_conserve_actual_goods():
    content, commander = rules(), recruit()
    inventory, balances = {}, {'steel': 60000, 'components': 12000, 'credits': 60000}
    initial = attributes(commander, content)
    for name, definition in content.equipment.items():
        assert craft(content, name, inventory, balances, set()) == {'steel': 10000, 'components': 2000, 'credits': 10000}
        equip(commander, content, name, inventory)
        assert inventory[name] == 0 and commander.equipment[definition.slot] == name
    assert set(balances.values()) == {0}
    assert attributes(commander, content) == {a: value + 4 for a, value in initial.items()}
    assert len(commander.equipment) == 6
    with pytest.raises(ValueError):
        craft(content, 'field_rifle', inventory, balances, set())
    for slot in list(commander.equipment):
        unequip(commander, content, slot, inventory)
    assert all(v == 1 for v in inventory.values())
    assert attributes(commander, content) == initial
    equip(commander, content, 'field_rifle', inventory)
    with pytest.raises(ValueError):
        equip(commander, content, 'field_rifle', inventory)
    assert inventory['field_rifle'] == 0


def test_invalid_content_or_state_cannot_inject_bonuses_or_free_items():
    content, commander = rules(), recruit()
    for values in [{'warfare': 1000}, dict.fromkeys(ATTRIBUTES, True)]:
        commander.base_attributes = values
        with pytest.raises(ValueError):
            validate(commander, content)
    data = content.model_dump()
    data['equipment']['field_rifle']['cost']['steel'] = 0
    with pytest.raises(ValidationError):
        CommanderRules.model_validate(data)
    commander = recruit()
    commander.equipment['armor'] = 'field_rifle'
    with pytest.raises(ValueError):
        validate(commander, content)
    commander = recruit()
    with pytest.raises(ValueError):
        assign(commander, content, 'army', None, 0)
    commander.skills = {'warfare_training': 1}
    with pytest.raises(ValueError):
        validate(commander, content)
    with pytest.raises(ValueError):
        reward(recruit(), content, 100, True)
    commander = recruit()
    commander.experience = 100 * 49 ** 2 + 1
    with pytest.raises(ValueError):
        validate(commander, content)
    commander = recruit()
    commander.condition = 'captured'
    with pytest.raises(ValueError):
        army_attack(commander, content, 0)


def test_swap_and_research_gated_crafting_are_atomic_and_do_not_duplicate_equipment():
    data = rules().model_dump()
    data['equipment']['tempered_rifle'] = {**data['equipment']['field_rifle'],
        'technology': 'steel_alloys', 'attributes': {'warfare': 8}}
    content, commander = CommanderRules.model_validate(data), recruit()
    inventory, balances = {'field_rifle': 1}, {'steel': 10000, 'components': 2000, 'credits': 10000}
    before = copy.deepcopy((inventory, balances))
    with pytest.raises(ValueError):
        craft(content, 'tempered_rifle', inventory, balances, set())
    assert (inventory, balances) == before
    craft(content, 'tempered_rifle', inventory, balances, {'steel_alloys'})
    equip(commander, content, 'field_rifle', inventory)
    old = attributes(commander, content)['warfare']
    equip(commander, content, 'tempered_rifle', inventory)
    assert attributes(commander, content)['warfare'] == old + 4
    assert inventory == {'field_rifle': 1, 'tempered_rifle': 0}
    unequip(commander, content, 'weapon', inventory)
    assert inventory == {'field_rifle': 1, 'tempered_rifle': 1}
    assert not any(balances.values())


def test_failed_assignment_does_not_partially_recover_or_change_role():
    content, commander = rules(), recruit()
    incapacitate(commander, content, 1)
    original = copy.deepcopy(commander)
    with pytest.raises(ValueError):
        assign(commander, content, 'army', None, 7 * HOUR_US)
    assert commander == original
    for now in [-1, True]:
        with pytest.raises(ValueError):
            recover(commander, content, now)
    assert commander == original
