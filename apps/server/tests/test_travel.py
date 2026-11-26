import random
from dataclasses import replace

import pytest

from app.combat.engine import Stack
from app.combat.rules import MilitaryCatalog
from app.content import load_catalog
from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q
from app.exploration.travel import consume, initial_supplies, plan_travel


def content():
    catalog = load_catalog("exploration-1")
    assert catalog.exploration and catalog.military
    data = catalog.military.model_dump()
    for unit in data["units"].values():
        unit["frost_resistance"] = 100
    return catalog.exploration.model_copy(update={"travel_permille":dict.fromkeys(catalog.exploration.travel_permille,1000)}), MilitaryCatalog.model_validate(data)


def test_known_distance_and_exact_fractional_supplies() -> None:
    rules, military = content()
    plan = plan_travel(91,rules,military,(Stack("r","frost_riflemen",1),),(8,8),(9,8),0)
    assert plan.points == ((8,8),(9,8),(8,8)) and plan.turn_index == 1
    assert plan.duration_us == 200_000_000 and plan.speed == 36
    assert plan.costs == {"food":17,"fuel":0}
    supplies = initial_supplies(plan)
    first = consume(plan,supplies,plan.durations_us[0])
    end = consume(plan,first,plan.durations_us[1])
    assert end == consume(plan,supplies,plan.duration_us)
    assert 0 < end["food"] < Q
    assert supplies["food"]-end["food"] == 300*plan.duration_us*FACTOR
    with pytest.raises(ValueError,match="depleted"):
        consume(plan,{"food":0,"fuel":0},1)


def test_split_consumption_and_slowest_army_speed_conserve_every_numerator() -> None:
    rules, military = content()
    stacks = (Stack("r","frost_riflemen",3),Stack("h","heavy_gunners",2))
    plan = plan_travel(77,rules,military,stacks,(18,18),(22,21),123)
    assert plan.speed == 24 and plan.food_per_hour == 1900
    assert plan.duration_us == 14*150_000_000
    for seed in range(30):
        randomizer = random.Random(seed)
        cuts = sorted({0,plan.duration_us,*[randomizer.randrange(plan.duration_us) for _ in range(20)]})
        supplies = initial_supplies(plan)
        for left,right in zip(cuts,cuts[1:]):
            supplies = consume(plan,supplies,right-left)
        assert supplies == consume(plan,initial_supplies(plan),plan.duration_us)
        assert all(0 <= value < Q for value in supplies.values())
    with pytest.raises(ValueError,match="cargo"):
        initial_supplies(replace(plan,cargo_milli=0))


def test_terrain_and_weather_change_travel_but_not_speed_or_personnel() -> None:
    rules, military = content()
    base = plan_travel(91,rules,military,(Stack("r","frost_riflemen",2),),(18,18),(19,18),0)
    cold = military.model_copy(update={"units":{**military.units,"frost_riflemen":military.units["frost_riflemen"].model_copy(update={"frost_resistance":0})}})
    exposed = plan_travel(91,rules,cold,(Stack("r","frost_riflemen",2),),(18,18),(19,18),0)
    slow = plan_travel(91,rules.model_copy(update={"travel_permille":dict.fromkeys(rules.travel_permille,2000)}),military,
                       (Stack("r","frost_riflemen",2),),(18,18),(19,18),0)
    assert exposed.duration_us > base.duration_us and slow.duration_us == base.duration_us*2
    assert exposed.food_per_hour == slow.food_per_hour == base.food_per_hour == 600
    with pytest.raises(ValueError,match="rail_requires_tracks"):
        plan_travel(1,rules,military,(Stack("rail","freight_train",1),),(8,8),(9,8),0)
    for count in (True,0,-1,1.5):
        with pytest.raises(ValueError):
            plan_travel(1,rules,military,(Stack("r","frost_riflemen",count),),(8,8),(9,8),0)
