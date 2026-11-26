from datetime import datetime

from app.worlds.models import WorldClock

MICROSECOND = 1_000_000


def game_time(clock: WorldClock, now: datetime) -> int:
    if clock.paused:
        return clock.game_us
    elapsed = now - clock.wall_anchor
    wall_us = max(0, (elapsed.days * 86400 + elapsed.seconds) * MICROSECOND + elapsed.microseconds)
    return clock.game_us + wall_us * clock.speed
