"""Immutable map-1 geography settings; no speculative controller infrastructure."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TERRAINS = ("frozen_plains", "iron_mountains", "dead_cities", "black_forest", "frozen_lakes", "thermal_valleys")


class ExplorationRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    algorithm: Literal["map-1"]
    size: Literal[256]
    region_size: Literal[32]
    spawn_spacing: Literal[10]
    city_vision: int = Field(ge=1, le=4)
    tile_meters: int = Field(ge=100, le=10000)
    travel_permille: dict[str, int]

    @model_validator(mode="after")
    def terrain_costs(self) -> "ExplorationRules":
        if set(self.travel_permille) != set(TERRAINS) or any(not 500 <= v <= 4000 for v in self.travel_permille.values()):
            raise ValueError("Every terrain requires a bounded travel cost")
        return self
