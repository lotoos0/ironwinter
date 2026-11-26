"""Validated immutable world catalogs; old worlds load their database snapshot."""
import hashlib
import json
import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

RESOURCE_IDS = ("coal", "oil", "ore", "steel", "fuel", "food", "components", "credits")


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    cost: dict[str, int]
    seconds: int = Field(gt=0, le=86400)
    max_level: int = Field(ge=1, le=20)
    workforce: int = Field(ge=0, le=60)
    requires: dict[str, int]
    unique: bool


class Construction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    parallel_per_command_level: int = Field(ge=1, le=4)
    workers_per_job: int = Field(ge=1)
    cancel_refund_percent: int = Field(ge=0, le=100)


class Catalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: str
    quantity_scale: int = Field(ge=1000, le=1000)
    starting_resources: dict[str, int]
    factions: list[str]
    buildings: dict[str, Definition]
    construction: Construction
    base_capacity: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_references(self) -> "Catalog":
        if set(self.starting_resources) != set(RESOURCE_IDS) or len(self.factions) != 4:
            raise ValueError("Invalid resources/factions")
        for name, definition in self.buildings.items():
            if not set(definition.cost) <= set(RESOURCE_IDS):
                raise ValueError("Unknown resource")
            if any(v < 0 for v in definition.cost.values()) or any(
                v < 0 or v > self.base_capacity for v in self.starting_resources.values()
            ):
                raise ValueError("Invalid quantities")
            visited = {name}

            def visit(node: str) -> None:
                for parent, level in self.buildings[node].requires.items():
                    if parent not in self.buildings or level < 1:
                        raise ValueError("Invalid prerequisite")
                    if parent in visited:
                        raise ValueError("Cyclic building prerequisites")
                    visited.add(parent)
                    visit(parent)
                    visited.remove(parent)
            visit(name)
        return self


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def load_catalog() -> Catalog:
    path = Path(os.environ.get("CATALOG_PATH", "game-data/catalog-v1.json"))
    if not path.exists():
        path = Path(__file__).resolve().parents[3] / "game-data/catalog-v1.json"
    return Catalog.model_validate_json(path.read_text(encoding="utf-8"))


def catalog_id(catalog: Catalog) -> str:
    return hashlib.sha256(canonical(catalog.model_dump()).encode()).hexdigest()


def scaled(base: int, level: int, numerator: int, denominator: int = 100) -> int:
    """Half-up integer rounding; no binary floating point in gameplay quantities."""
    divisor = denominator ** (level - 1)
    value = base * numerator ** (level - 1)
    if not 1 <= level <= 20:
        raise ValueError("Invalid level")
    return int((2 * value + divisor) // (2 * divisor))
