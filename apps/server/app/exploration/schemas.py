from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class Contact(BaseModel):
    city_id: UUID
    name: str
    faction: str


class CampContact(BaseModel):
    id: UUID
    kind: str
    phase: str
    stage: int
    generation: int
    units: dict[str,int]
    next_change_us: int | None
    remaining_hp_milli: int | None = None
    maximum_hp_milli: int | None = None


class OutpostContact(BaseModel):
    id: UUID
    name: str
    kind: str
    level: int
    owner: Contact


class TileIntel(BaseModel):
    terrain: str
    resource: str | None
    city: Contact | None
    camp: CampContact | None = None
    outpost: OutpostContact | None = None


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
    catching_up: bool = False
