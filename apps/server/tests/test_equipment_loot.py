from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.commanders.loot import EquipmentCargo, bulk, drops, fit
from app.commanders.loot_persistence import abandon, collect, fit_mission, read
from app.content import Catalog, catalog_id, load_catalog
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.missions import Mission
from app.exploration.provisions import Provisions


def catalog():
    data = load_catalog('commanders-1').model_dump(exclude_unset=True)
    data['version'] = 'equipment-loot-test'
    data['commanders']['expedition_loot'] = {'raider_camp': [
        {'item': 'field_rifle', 'quantity': 1, 'chance_permille': 1000},
        {'item': 'winter_coat', 'quantity': 2, 'chance_permille': 500, 'minimum_stage': 2},
    ]}
    data['commanders']['equipment']['rare_rifle'] = {'slot': 'weapon', 'rarity': 'rare',
        'attributes': {'warfare': 8}, 'cost': {'steel': 20}}
    return Catalog.model_validate(data)


def mission():
    return Mission(id=uuid4(), battle_id=None, equipment_cargo={},
        supplies={'food': 1000 * Q, 'fuel': 500 * Q}, loot={'steel': 4000})


def test_seeded_generation_drops_are_repeatable_and_preserve_old_catalog_hash():
    assert catalog_id(load_catalog('commanders-1')) == '92c0e2e4215b9a88dabb8492f0072788217184ad2ee39567979a70c863ef88b7'
    rules = catalog().commanders
    camp = UUID(int=42)
    assert drops(rules, 46, camp, 0, 'raider_camp', 1) == {'field_rifle': 1}
    series = [drops(rules, 46, camp, generation, 'raider_camp', 2) for generation in range(100)]
    assert series == [drops(rules, 46, camp, generation, 'raider_camp', 2) for generation in range(100)]
    assert any('winter_coat' in d for d in series) and any('winter_coat' not in d for d in series)
    assert all(d['field_rifle'] == 1 and d.get('winter_coat', 0) in (0, 2) for d in series)
    assert drops(rules, 46, camp, 0, 'unknown', 1) == {}
    with pytest.raises(ValueError):
        drops(rules, 46, camp, True, 'raider_camp', 1)


def test_item_bulk_and_rarity_priority_respect_capacity_without_fractional_items():
    rules = catalog().commanders
    items = {'field_rifle': 1, 'rare_rifle': 1}
    kept, lost = fit(rules, items, 1500)
    assert kept == {'rare_rifle': 1} and lost == {'field_rifle': 1}
    assert bulk(rules, kept) == 1000
    assert fit(rules, items, 999) == ({}, items)
    for bad in [{'field_rifle': True}, {'field_rifle': 0}, {'field_rifle': -1}, {'field_rifle': 1.5}]:
        with pytest.raises(ValidationError):
            EquipmentCargo(carried=bad)
    with pytest.raises(ValueError):
        bulk(rules, {'forged_item': 1})


def test_supplies_then_items_then_resources_and_capacity_loss_are_conserved_once():
    content = catalog()
    route, stock = mission(), Provisions(300, 200, 3000)
    source = uuid4()
    assert collect(route, content, stock, source, {'field_rifle': 1}) == {'field_rifle': 1}
    assert route.supplies == {'food': 1000 * Q, 'fuel': 500 * Q}
    assert route.loot == {'steel': 500}
    assert stock.cargo_milli == 3000
    assert sum(route.supplies.values()) + sum(route.loot.values()) * Q + bulk(content.commanders, read(route).carried) * Q == 3000 * Q
    assert stock.abandoned == {'steel': 3500 * Q}
    fit_mission(route, content, stock, content.npc.loot_priority)
    assert stock.abandoned == {'steel': 3500 * Q}
    stock.cargo_milli = 0
    fit_mission(route, content, stock, content.npc.loot_priority)
    assert read(route).carried == {} and read(route).abandoned == {'field_rifle': 1}
    assert not route.loot and not any(route.supplies.values())
    assert stock.abandoned == {'steel': 4000 * Q, 'food': 1000 * Q, 'fuel': 500 * Q}
    fit_mission(route, content, stock, content.npc.loot_priority)
    assert read(route).abandoned == {'field_rifle': 1}
    with pytest.raises(RuntimeError, match='already assigned'):
        collect(route, content, stock, source, {'field_rifle': 1})


def test_destroyed_or_recorded_equipment_keeps_a_source_and_never_materializes_twice():
    content, route = catalog(), mission()
    stock = Provisions(300, 200, 5000)
    collect(route, content, stock, uuid4(), {'field_rifle': 2})
    abandon(route)
    abandon(route)
    assert read(route).carried == {} and read(route).abandoned == {'field_rifle': 2}
    route.battle_id = uuid4()
    with pytest.raises(RuntimeError, match='source differs'):
        read(route)


def test_catalog_rejects_unknown_or_cooperative_equipment_drop_sources():
    for kind, item in [('invented_camp', 'field_rifle'), ('industrial_colossus', 'field_rifle'),
                       ('raider_camp', 'invented_item')]:
        data = load_catalog('commanders-1').model_dump(exclude_unset=True)
        data['commanders']['expedition_loot'] = {kind: [{'item': item, 'chance_permille': 1000}]}
        with pytest.raises(ValidationError):
            Catalog.model_validate(data)
