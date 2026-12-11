"""Fuel availability at exact physical scheduling boundaries."""
import pytest

from app.economy.engine import FACTOR
from app.exploration.provisions import Provisions, consume_carried


@pytest.mark.parametrize('elapsed', [0, 1000000])
def test_exact_fuel_depletion_marks_next_leg_slow_without_negative_stock(elapsed):
    state = Provisions(food_rate=0, fuel_rate=2, cargo_milli=1000)
    supplies = {'food': 100, 'fuel': 2*elapsed*FACTOR}
    left = consume_carried(state, supplies, elapsed)
    assert left == {'food': 100, 'fuel': 0}
    assert state.slow and state.hungry_us == 0


def test_positive_fuel_remainder_and_nonfuel_force_do_not_inherit_slow_flag():
    state = Provisions(food_rate=0, fuel_rate=2, cargo_milli=1000, slow=True)
    left = consume_carried(state, {'food': 100, 'fuel': 2*1000000*FACTOR+1}, 1000000)
    assert left == {'food': 100, 'fuel': 1} and not state.slow
    state.fuel_rate, state.slow = 0, True
    assert consume_carried(state, left, 0) == left and not state.slow
