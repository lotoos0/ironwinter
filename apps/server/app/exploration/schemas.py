from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class Contact(BaseModel):
    city_id: UUID
    name: str
    faction: str


class TileIntel(BaseModel):
    terrain: str
    resource: str | None
    city: Contact | None


class TileView(BaseModel):
    x: int
    y: int
    visibility: Literal["unknown", "explored", "visible"]
    observed_us: int | None
    intel: TileIntel | None


class Position(BaseModel):
    x: int
    y: int


class MapView(BaseModel):
    size: int
    region_size: int
    origin: Position
    game_us: int
    tiles: list[TileView]
