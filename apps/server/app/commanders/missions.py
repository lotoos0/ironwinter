"""Owned commander capabilities compose with technology before immutable dispatch."""
from uuid import UUID

from sqlalchemy.orm import Session

from app.cities.models import City
from app.commanders import engine, persistence
from app.content import Catalog
from app.exploration.travel import TravelModifiers
from app.worlds.models import World


def modifiers(db: Session, world: World, city: City, catalog: Catalog,
              army_id: UUID, game_us: int, base: TravelModifiers) -> TravelModifiers:
    if catalog.commanders is None:
        return base
    row = persistence.assigned(db, world, city, army_id)
    if row is None:
        return base
    bonus = engine.army_travel(persistence.load(row, catalog.commanders), catalog.commanders, game_us)
    return TravelModifiers(cargo_permille=min(500, base.cargo_permille + bonus["cargo_permille"]),
        fuel_reduction_permille=min(300, base.fuel_reduction_permille + bonus["fuel_reduction_permille"]),
        speed_permille=max(-200, min(300, base.speed_permille + bonus["speed_permille"])),
        vision_tiles=min(2, base.vision_tiles + bonus["vision_tiles"]),
        frost_resistance=min(20, base.frost_resistance + bonus["frost_resistance"]))
