import pytest

from app.season_clock import DAY_US, SeasonClock, Window


@pytest.mark.parametrize('days', [90, 119, 120, 180])
def test_season_phase_transitions_use_proportional_half_open_boundaries(days):
    clock = SeasonClock(123456, days)
    assert clock.phase(clock.start_us - 1) is None
    assert clock.phase(clock.start_us) == 'awakening'
    assert clock.phase(clock.window.end_us - 1) == 'final_winter'
    assert clock.phase(clock.window.end_us) is None
    for day, old, new in [(15, 'awakening', 'expansion'), (45, 'expansion', 'resource_wars'),
                          (90, 'resource_wars', 'final_winter')]:
        boundary = clock.start_us + (day * days * DAY_US + 119) // 120
        assert clock.phase(boundary - 1) == old
        assert clock.phase(boundary) == new


def test_quest_periods_reset_at_exact_boundaries_and_last_week_ends_with_season():
    clock = SeasonClock(333)
    start, end = clock.window.start_us, clock.window.end_us
    assert clock.quest_window('daily', start - 1) is None
    assert clock.quest_window('daily', start + DAY_US - 1) == Window(start, start + DAY_US)
    assert clock.quest_window('daily', start + DAY_US) == Window(start + DAY_US, start + 2 * DAY_US)
    assert clock.quest_window('weekly', start + 7 * DAY_US) == Window(start + 7 * DAY_US, start + 14 * DAY_US)
    assert clock.quest_window('weekly', end - 1) == Window(start + 119 * DAY_US, end)
    assert clock.quest_window('weekly', end) is None
    assert clock.quest_window('tutorial', start) == clock.window
    assert clock.quest_window('seasonal', end - 1) == clock.window


@pytest.mark.parametrize(('start', 'days'), [(-1, 120), (0, 89), (0, 181), (True, 120), (0, 120.0)])
def test_invalid_season_configuration_is_rejected(start, days):
    with pytest.raises(ValueError):
        SeasonClock(start, days)
