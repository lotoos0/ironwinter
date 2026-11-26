from dataclasses import asdict

from sqlalchemy.orm import Session

from app.weather.engine import HOUR_US, forecast, fronts_at, weather_at
from app.weather.models import WeatherFront, WeatherRegion
from app.worlds.models import World


def save_weather(db: Session, world: World, game_us: int) -> None:
    observed_us = game_us // HOUR_US * HOUR_US
    for front in fronts_at(world.seed, observed_us):
        row = db.get(WeatherFront, (world.id, front.number))
        phase = observed_us // (3 * HOUR_US) * (3 * HOUR_US)
        if row is not None and row.valid_from_us > phase:
            continue
        if row is None:
            row = WeatherFront(world_id=world.id, number=front.number)
            db.add(row)
        row.valid_from_us = phase
        row.x, row.y, row.radius, row.cooling = front.x, front.y, front.radius, front.cooling
    for region in range(64):
        region_row = db.get(WeatherRegion, (world.id, region))
        if region_row is not None and region_row.observed_us >= observed_us:
            continue
        current = weather_at(world.seed, region, observed_us)
        if region_row is None:
            region_row = WeatherRegion(world_id=world.id, region=region)
            db.add(region_row)
        region_row.observed_us, region_row.temperature, region_row.kind = observed_us, current.temperature, current.kind
        region_row.forecast = [asdict(prediction) for prediction in forecast(world.seed, region, observed_us)]
    db.flush()
