"""Season and quest boundaries in world simulation microseconds."""

from dataclasses import dataclass
from typing import Literal

from app.simulation.clock import MICROSECOND

DAY_US = 86400 * MICROSECOND
DEFAULT_SEASON_DAYS = 120

Phase = Literal['awakening', 'expansion', 'resource_wars', 'final_winter']
Cadence = Literal['tutorial', 'daily', 'weekly', 'seasonal', 'resource_wars', 'final_winter']


@dataclass(frozen=True)
class Window:
    start_us: int
    end_us: int

    def contains(self, at_us: int) -> bool:
        return self.start_us <= at_us < self.end_us


@dataclass(frozen=True)
class SeasonClock:
    start_us: int
    days: int = DEFAULT_SEASON_DAYS

    def __post_init__(self) -> None:
        if type(self.start_us) is not int or self.start_us < 0:
            raise ValueError('Season start must be nonnegative simulation microseconds')
        if type(self.days) is not int or not 90 <= self.days <= 180:
            raise ValueError('Season length must be 90 to 180 days')

    @property
    def window(self) -> Window:
        return Window(self.start_us, self.start_us + self.days * DAY_US)

    def phase(self, at_us: int) -> Phase | None:
        if not self.window.contains(at_us):
            return None
        # Round scaled boundaries up to the nearest simulation microsecond.
        elapsed = (at_us - self.start_us) * 120
        if elapsed < self.days * 15 * DAY_US:
            return 'awakening'
        if elapsed < self.days * 45 * DAY_US:
            return 'expansion'
        if elapsed < self.days * 90 * DAY_US:
            return 'resource_wars'
        return 'final_winter'

    def quest_window(self, cadence: Cadence, at_us: int) -> Window | None:
        if not self.window.contains(at_us):
            return None
        if cadence in ('tutorial', 'seasonal'):
            return self.window
        if cadence in ('resource_wars', 'final_winter'):
            opening, closing = (45, 90) if cadence == 'resource_wars' else (90, 120)
            start = self.start_us + (self.days * opening * DAY_US + 119) // 120
            end = self.start_us + (self.days * closing * DAY_US + 119) // 120
            window = Window(start, end)
            return window if window.contains(at_us) else None
        widths = {'daily': DAY_US, 'weekly': 7 * DAY_US}
        width = widths[cadence]
        start = self.start_us + (at_us - self.start_us) // width * width
        return Window(start, min(start + width, self.window.end_us))
