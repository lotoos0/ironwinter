"""Versioned modular outpost kits; no unused research or AI infrastructure."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.exploration.rules import TERRAINS

KINDS = {"mining", "oil", "military", "logistics", "research", "thermal"}


class OutpostDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    cost: dict[str, int]
    inputs_per_hour: dict[str, int]
    outputs_per_hour: dict[str, int]
    deposits: list[str]
    terrains: list[str]
    capacity: int = Field(ge=1000, le=20000)
    vision: int = Field(ge=1, le=4)
    heating_coal_per_hour: int = Field(ge=0, le=20)
    research_speed_permille: int = Field(default=0, ge=0, le=100)


class OutpostRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    algorithm: Literal["outpost-1"]
    crew: int = Field(ge=1, le=10)
    crew_bulk_milli: int = Field(ge=1000, le=20000)
    reserve_real_hours: int = Field(ge=24, le=72)
    startup_input_hours: int = Field(ge=1, le=24)
    maximum_level: int = Field(ge=1, le=20)
    definitions: dict[str, OutpostDefinition]

    @model_validator(mode="after")
    def kinds(self) -> "OutpostRules":
        if set(self.definitions) != KINDS:
            raise ValueError("All six outpost types require functional definitions")
        for d in self.definitions.values():
            if (
                not d.cost
                or not d.outputs_per_hour
                or set(d.inputs_per_hour) & set(d.outputs_per_hour)
            ):
                raise ValueError("Invalid outpost recipe/kit")
            if any(
                type(a) is not int or not 1 <= a <= 100000
                for group in (d.cost, d.inputs_per_hour, d.outputs_per_hour)
                for a in group.values()
            ):
                raise ValueError("Invalid outpost quantities")
            if (
                len(d.deposits) != len(set(d.deposits))
                or not set(d.deposits) <= {"coal", "ore", "oil", "food"}
                or len(d.terrains) != len(set(d.terrains))
                or not set(d.terrains) <= set(TERRAINS)
            ):
                raise ValueError("Invalid outpost geography")
        if any(d.research_speed_permille for kind, d in self.definitions.items() if kind != "research"):
            raise ValueError("Only research posts may provide research support")
        mining = self.definitions["mining"]
        if (
            set(mining.deposits) != {"coal", "ore"}
            or set(mining.outputs_per_hour) != {"coal", "ore"}
            or self.definitions["oil"].deposits != ["oil"]
        ):
            raise ValueError("Extractors require matching actual deposits")
        return self
