"""weather-1: seeded moving fronts on an 8×8 regional grid; no human-input dependency."""
import hashlib
from dataclasses import dataclass

HOUR_US = 3_600_000_000


def sample(seed: int, *parts: object) -> int:
    material = ":".join(str(part) for part in ("weather-1", seed, *parts))
    return int.from_bytes(hashlib.sha256(material.encode("ascii")).digest()[:8], "big")


@dataclass(frozen=True)
class Front:
    number: int
    x: int
    y: int
    radius: int
    cooling: int


@dataclass(frozen=True)
class Weather:
    region: int
    valid_from_us: int
    temperature: int
    kind: str
    fronts: tuple[Front, ...]


def fronts_at(seed: int, game_us: int) -> tuple[Front, ...]:
    step = game_us // (3 * HOUR_US)
    result = []
    for number in range(4):
        origin = sample(seed, number, "origin")
        direction = ((1, 0), (-1, 0), (0, 1), (0, -1))[sample(seed, number, "wind") % 4]
        result.append(Front(number, (origin % 8 + direction[0] * step) % 8,
                            (origin // 8 % 8 + direction[1] * step) % 8,
                            1 + sample(seed, number, "width") % 2,
                            (10, 15, 25, 35, 45)[sample(seed, number, step // 8, "strength") % 5]))
    return tuple(result)


def weather_at(seed: int, region: int, game_us: int) -> Weather:
    if not 0 <= region < 64 or game_us < 0:
        raise ValueError("Invalid region/time")
    fronts = fronts_at(seed, game_us)
    x, y = region % 8, region // 8
    cooling = 0
    for front in fronts:
        dx, dy = abs(x - front.x), abs(y - front.y)
        distance = min(dx, 8 - dx) + min(dy, 8 - dy)
        if distance <= front.radius:
            cooling = max(cooling, front.cooling)
    temperature = -20 - int(sample(seed, region, "altitude") % 6) - cooling
    kind = ("white_death" if temperature <= -60 else "blizzard" if temperature <= -50
            else "deep_freeze" if temperature <= -40 else "severe_frost" if temperature <= -30
            else "cold")
    return Weather(region, game_us // (3 * HOUR_US) * (3 * HOUR_US), temperature, kind, fronts)


@dataclass(frozen=True)
class Forecast:
    game_us: int
    predicted_temperature: int
    uncertainty: int


def forecast(seed: int, region: int, game_us: int) -> tuple[Forecast, ...]:
    result = []
    for hours, uncertainty in ((1, 2), (3, 5), (6, 10), (12, 15)):
        target = (game_us // HOUR_US + hours) * HOUR_US
        actual = weather_at(seed, region, target).temperature
        noise = sample(seed, region, target, "forecast") % (2 * uncertainty + 1) - uncertainty
        result.append(Forecast(target, actual + int(noise), uncertainty))
    return tuple(result)
