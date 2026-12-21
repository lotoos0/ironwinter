import copy
from dataclasses import replace
from uuid import UUID

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.cities.models import City
from app.combat.engine import Environment, Side, Stack, simulate
from app.combat.snapshot import fingerprint, result_adapter, restore_result
from app.content import Catalog, catalog_id, load_catalog
from app.database import sessions
from app.economy.engine import Building, advance
from app.economy.persistence import load_state
from app.economy.snapshot import export_snapshot, restore_snapshot
from app.economy.timeline import research_factor
from app.exploration.mission_service import quoted_plan
from app.exploration.mission_schemas import DispatchScout
from app.exploration.models import CityPosition
from app.simulation.clock import game_time
from app.worlds.models import WorldClock
from datetime import UTC, datetime
from app.military.models import Army, UnitStack
from app.simulation.models import Job
from app.weather.engine import HOUR_US
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_city import admin_command, command, player
from tests.test_economy_engine import city
from tests.test_m4_progression import advance as advance_world


def test_faction_catalog_requires_four_bounded_profiles_and_preserves_old_hash():
    catalog = load_catalog("factions-1")
    assert set(catalog.faction_rules) == set(catalog.factions)
    assert catalog_id(load_catalog("research-3")) == "941bb76c790a31bdd14ef918c8f6e301e8c57a6d5a4a972215d3dfed37e5a496"
    for mutate in [lambda d: d["faction_rules"].pop("foundry"),
                   lambda d: d["faction_rules"]["foundry"]["output_permille"].update(missing=10),
                   lambda d: d["faction_rules"]["black_oil"].update(armor_permille=3000)]:
        data = catalog.model_dump()
        mutate(data)
        with pytest.raises(ValidationError):
            Catalog.model_validate(data)


@pytest.mark.parametrize("faction", ["black_oil", "iron_rail", "eternal_flame", "foundry"])
@pytest.mark.parametrize("speed", [1, 5, 10])
def test_faction_basic_producing_city_offline_day_has_exact_split_checkpoint_equivalence(faction, speed):
    catalog = load_catalog("factions-1")
    whole = city(speed=speed)
    whole.faction = faction
    whole.buildings.append(Building(4, "research_institute", 1, 1))
    split = copy.deepcopy(whole)
    target = 24 * speed * HOUR_US
    while whole.time_us < target:
        advance(whole, catalog, target)
    for timestamp in [1, HOUR_US // 3, HOUR_US, 3 * HOUR_US, target]:
        while split.time_us < timestamp:
            advance(split, catalog, timestamp)
    assert split == whole
    assert restore_snapshot(export_snapshot(whole, catalog), catalog) == whole
    assert whole.population >= 95
    assert all(amount >= 0 for amount in whole.stocks.values())


def test_industry_insulation_and_research_tradeoffs_affect_actual_simulation():
    catalog = load_catalog("factions-1")
    baseline = city()
    baseline.setting, baseline.buildings[0].level, baseline.automation = 3, 3, False
    baseline.population = 200  # Explicit operating-city fixture, not a production grant.
    baseline.buildings.extend([Building(4, "iron_mine", 1, 1), Building(5, "steelworks", 1, 1),
        Building(6, "workshop", 1, 1), Building(7, "refinery", 1, 1), Building(8, "research_institute", 1, 1)])
    reference = copy.deepcopy(baseline)
    ordinary = advance(reference, load_catalog("research-3"), HOUR_US // 4)
    foundry = copy.deepcopy(baseline)
    foundry.faction = "foundry"
    result = advance(foundry, catalog, HOUR_US // 4)
    assert all(result.produced[r] > ordinary.produced[r] for r in ["ore", "steel", "components"])
    assert research_factor(foundry, catalog, 8) > research_factor(reference, load_catalog("research-3"), 8)
    flame = copy.deepcopy(baseline)
    flame.faction = "eternal_flame"
    advance(flame, catalog, HOUR_US // 4)
    assert research_factor(flame, catalog, 8) < research_factor(reference, load_catalog("research-3"), 8)
    oil = copy.deepcopy(baseline)
    oil.faction = "black_oil"
    boosted = advance(oil, catalog, HOUR_US // 4)
    assert boosted.produced["fuel"] > ordinary.produced["fuel"]
    assert oil.plan.core_temperature == reference.plan.core_temperature - 200


def test_per_side_faction_combat_does_not_buff_enemy_and_keeps_legacy_result_hash_shape():
    catalog = load_catalog("factions-1")
    military = catalog.military
    a = Side((Stack("a", "frost_riflemen", 30),))
    d = Side((Stack("d", "frost_riflemen", 30),))
    environment = Environment("frozen_plains", -60)
    old = simulate(military, a, d, environment, 71)
    flame = simulate(military, replace(a, faction=catalog.faction_profile("eternal_flame").combat()), d, environment, 71)
    first, upgraded = old.rounds[0], flame.rounds[0]
    assert sum(h.damage_milli for h in upgraded.attacker_hits) > sum(h.damage_milli for h in first.attacker_hits)
    assert upgraded.defender_hits == first.defender_hits
    assert upgraded.attacker_hits[0].faction == 1100 and upgraded.attacker_hits[0].weather > first.attacker_hits[0].weather
    assert upgraded.attacker_morale > first.attacker_morale
    assert flame.attacker_initial.faction is not None and flame.defender_initial.faction is None
    assert flame == simulate(military, flame.attacker_initial, d, environment, 71)
    data = result_adapter.dump_python(old, mode="json", exclude_none=True)
    assert "faction" not in data["attacker_initial"]
    assert "faction" not in data["rounds"][0]["attacker_hits"][0]
    expected = fingerprint({"result": data, "effects": {}})
    restored = restore_result({k: v for k, v in data.items() if k != "rounds"}, data["rounds"], {}, expected)
    assert restored == old
    assert fingerprint({"result": result_adapter.dump_python(simulate(military, restored.attacker_initial,
        restored.defender_initial, environment, 71), mode="json", exclude_none=True), "effects": {}}) == expected
    tanks = Side((Stack("tanks", "bulwark", 3),))
    anti_armor = Side((Stack("grenadiers", "iron_grenadiers", 30),))
    baseline_tanks = simulate(military, anti_armor, tanks, Environment("frozen_plains", -20), 71)
    protected_tanks = simulate(military, anti_armor, replace(tanks, faction=catalog.faction_profile("black_oil").combat()),
                               Environment("frozen_plains", -20), 71)
    assert sum(h.damage_milli for h in protected_tanks.rounds[0].attacker_hits) < sum(h.damage_milli for h in baseline_tanks.rounds[0].attacker_hits)


@pytest.mark.parametrize("faction", ["black_oil", "iron_rail", "eternal_flame", "foundry"])
def test_real_faction_choice_recruitment_cost_and_authoritative_state(faction):
    with player(admin=True) as operator, player() as outsider:
        made = admin_command(operator, "/worlds", {"name": "Faction Integration", "ruleset": "factions-1",
            "mode": "development", "speed": 1, "reason": "Verify actual faction choices and recruitment"})
        assert made.status_code == 201, made.text
        wid = UUID(made.json()["world_id"])
        profiles = operator.get(f"/api/v1/worlds/{wid}/factions")
        assert outsider.get(f"/api/v1/worlds/{wid}/factions").status_code == 404
        assert profiles.status_code == 200 and set(profiles.json()) == set(load_catalog("factions-1").factions)
        joined = command(operator, f"/{wid}/join", {"faction": faction, "city_name": "Faction Hearth"})
        assert joined.status_code == 200, joined.text
        cid = UUID(joined.json()["result"]["city_id"])
        assert command(operator, f"/{wid}/join", {"faction": "foundry", "city_name": "Switch attempt"}).status_code == 409
        assert command(operator, f"/{wid}/city/construction", {"plot": 2, "building": "barracks"}).status_code == 200
        advance_world(operator, wid, 1200)
        view = operator.get(f"/api/v1/worlds/{wid}/military").json()
        option = next(o for o in view["catalog"] if o["unit"] == "frost_riflemen")
        trained = command(operator, f"/{wid}/military/recruit", {"plot": 2, "unit": "frost_riflemen", "count": 2})
        assert trained.status_code == 200, trained.text
        assert trained.json()["result"]["cost"] == {r: v * 2 for r, v in option["unit_cost"].items()}
        advance_world(operator, wid, 9000)
        with sessions() as db:
            world, city_row = db.get(World, wid), db.get(City, cid)
            state = load_state(db, world, city_row, world_catalog(db, world))
            assert state.faction == faction
            assert db.get(Job, UUID(trained.json()["result"]["job_id"])).status == "completed"
        made_army = command(operator, f"/{wid}/armies", {"name": "Faction Patrol"})
        assert made_army.status_code == 200, made_army.text
        aid = UUID(made_army.json()["result"]["army_id"])
        with sessions() as db:
            garrison = db.scalar(select(Army).where(Army.world_id == wid, Army.city_id == cid, Army.kind == "garrison"))
            gid = str(garrison.id)
        assert command(operator, f"/{wid}/armies/transfer", {"source_id": gid, "target_id": str(aid),
            "unit": "frost_riflemen", "count": 2}).status_code == 200
        with sessions() as db:
            world, city_row = db.get(World, wid), db.get(City, cid)
            catalog = world_catalog(db, world)
            position = db.get(CityPosition, (wid, cid))
            body = DispatchScout(army_id=aid, x=position.x+3, y=position.y)
            plan = quoted_plan(db, world, city_row, catalog, body, game_time(db.get(WorldClock, wid), datetime.now(UTC)))
            profile = catalog.faction_profile(faction)
            assert plan.modifiers.cargo_permille == profile.mission_cargo_permille
            assert plan.modifiers.speed_permille == profile.mission_speed_permille
            assert plan.modifiers.fuel_reduction_permille == profile.mission_fuel_reduction_permille
            assert plan.modifiers.frost_resistance == profile.frost_resistance
            assert db.get(UnitStack, (wid, aid, "frost_riflemen")).count == 2
        assert operator.get(f"/api/v1/worlds/{wid}/city").json()["faction_effects"] == profiles.json()[faction]
        battle = admin_command(operator, f"/worlds/{wid}/skirmish", {"army_id": str(aid),
            "confirm_losses": True, "enemy_units": [{"unit": "frost_riflemen", "count": 1}],
            "terrain": "frozen_plains", "seed": 871, "reason": "Verify actual faction battle snapshot and replay"})
        assert battle.status_code == 200, battle.text
        bid = battle.json()["result"]["battle_id"]
        report = operator.get(f"/api/v1/worlds/{wid}/reports/{bid}")
        assert report.status_code == 200, report.text
        combat = load_catalog("factions-1").faction_profile(faction).combat()
        assert report.json()["attacker_initial"].get("faction") == (combat.model_dump() if combat else None)
        assert report.json()["defender_initial"].get("faction") is None
        replay = operator.get(f"/api/v1/worlds/{wid}/reports/{bid}/replay")
        assert replay.status_code == 200 and replay.json()["matches"], replay.text


def test_public_faction_rules_are_available_before_join_without_exposing_private_city_state():
    with player(admin=True) as operator, player() as visitor:
        made = admin_command(operator, "/worlds", {"name": "Faction Choice Public", "ruleset": "factions-1",
            "mode": "public", "reason": "Public pre-join faction choice verification"})
        assert made.status_code == 201, made.text
        wid = made.json()["world_id"]
        profiles = visitor.get(f"/api/v1/worlds/{wid}/factions")
        assert profiles.status_code == 200 and set(profiles.json()) == set(load_catalog("factions-1").factions)
        assert visitor.get(f"/api/v1/worlds/{wid}/city").status_code == 404
        joined = command(visitor, f"/{wid}/join", {"faction": "black_oil", "city_name": "Visitor Hearth"})
        assert joined.status_code == 200, joined.text
        assert visitor.get(f"/api/v1/worlds/{wid}/city").json()["faction_effects"] == profiles.json()["black_oil"]


@pytest.mark.parametrize("ruleset", ["factions-1", "multiplayer-1"])
def test_black_oil_reduces_actual_stationed_and_carried_fuel_after_real_carrier_training(ruleset):
    from tests.test_outpost_founding import prepared

    with player(admin=True) as operator:
        wid, cid, aid, body = prepared(operator, ruleset=ruleset, faction="black_oil")
        with sessions() as db:
            world, owned = db.get(World, wid), db.get(City, cid)
            catalog = world_catalog(db, world)
            unit = catalog.military.units["supply_crawler"]
            state = load_state(db, world, owned, catalog)
            expected = catalog.faction_profile("black_oil").stationed_fuel(unit.fuel_per_hour)
            assert 0 < expected < unit.fuel_per_hour
            assert state.military_fuel_per_hour == expected
            plan = quoted_plan(db, world, owned, catalog, DispatchScout(army_id=aid, x=body["x"], y=body["y"]),
                               game_time(db.get(WorldClock, wid), datetime.now(UTC)))
            assert plan.fuel_per_hour == expected
        assert operator.get(f"/api/v1/worlds/{wid}/military").json()["fuel_per_hour"] == expected


@pytest.mark.parametrize('count', [5, 6, 7, 15, 30])
def test_multiplayer_black_oil_matched_armor(count):
    catalog = load_catalog('multiplayer-1')
    profile = catalog.faction_profile('black_oil')
    attacker = Side((Stack('grenadiers', 'iron_grenadiers', count),))
    tanks = Side((Stack('tanks', 'bulwark', 3),))
    armored = replace(tanks, faction=profile.combat())
    for temperature in (-20, -60):
        environment = Environment('frozen_plains', temperature)
        damage = [0, 0]
        survivors = [0, 0]
        wins = [0, 0]
        losses = [0, 0]
        for seed in range(100):
            for i, defenders in enumerate((tanks, armored)):
                result = simulate(catalog.military, attacker, defenders, environment, seed)
                damage[i] += sum(hit.damage_milli for hit in result.rounds[0].attacker_hits)
                survivors[i] += sum(stack.count for stack in result.defender_survivors)
                wins[i] += result.winner == 'defender'
                losses[i] += result.winner == 'attacker'
        assert losses[1] <= losses[0]
        if count == 6:
            assert losses[1] < losses[0]
        assert 0 < damage[1] < damage[0]
        assert survivors[1] >= survivors[0] and wins[1] >= wins[0]


def test_multiplayer_black_oil_refinery_and_crawler():
    catalog = load_catalog('multiplayer-1')
    profile = catalog.faction_profile('black_oil')
    base = city()
    base.setting, base.buildings[0].level, base.automation = 3, 3, False
    base.buildings.append(Building(4, 'refinery', 1, 1))
    output = []
    for faction in ('iron_rail', 'black_oil'):
        state = copy.deepcopy(base)
        state.faction = faction
        output.append(advance(state, catalog, HOUR_US // 4).produced['fuel'])
    crawler = catalog.military.units['supply_crawler']
    assert profile.stationed_fuel(crawler.fuel_per_hour) * 10 == crawler.fuel_per_hour * 9
    assert output[1] * 10 == output[0] * 11 > 0
