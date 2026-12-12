import pytest

from app.combat.engine import Stack
from app.diplomacy.escort_travel import plan_approach
from tests.test_travel import content


def approach(start, end, wait=0):
    rules, military = content()
    return plan_approach(91, rules, military, (Stack("r", "frost_riflemen", 1),),
                         (8, 8), (9, 8), 7, start, end, maximum_wait_us=wait)


def test_exclusive_convoy_departure():
    assert approach(0, 100_000_008).durations_us == (100_000_000, 100_000_000)
    with pytest.raises(ValueError, match='rendezvous_unreachable'):
        approach(0, 100_000_007)


def test_approach_wait_counts_towards_food_and_capacity():
    plan = approach(200_000_007, 200_000_008, 100_000_000)
    assert plan.durations_us == (200_000_000, 100_000_000)
    assert plan.costs == {'food': 25, 'fuel': 0}
    with pytest.raises(ValueError, match='rendezvous_wait_limit'):
        approach(200_000_007, 200_000_008, 99_999_999)
    with pytest.raises(ValueError, match='mission_cargo_capacity'):
        approach(10**16, 10**16 + 1, 10**16)
