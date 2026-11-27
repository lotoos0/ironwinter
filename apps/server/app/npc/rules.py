"""Versioned PvE actors, bounded growth and seeded rewards; no civilization AI."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CampDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    units: dict[str, int] = Field(min_length=1, max_length=8)
    growth_units: dict[str, int] = Field(min_length=1, max_length=8)
    maximum_stage: int = Field(ge=1, le=10)
    growth_hours: int = Field(ge=1, le=168)
    respawn_hours: int = Field(ge=1, le=168)
    loot: dict[str, int] = Field(min_length=1, max_length=8)
    cooperative: bool = False

    @model_validator(mode="after")
    def positive_quantities(self) -> "CampDefinition":
        if any(not 1 <= count <= 1000 for group in (self.units, self.growth_units) for count in group.values()):
            raise ValueError("Invalid camp force quantities")
        if any(not 1 <= amount <= 100000 for amount in self.loot.values()):
            raise ValueError("Invalid camp rewards")
        return self


class RaidRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    grace_real_hours: int = Field(ge=72, le=168)
    warning_real_hours: int = Field(ge=6, le=48)
    interval_real_hours: int = Field(ge=24, le=168)
    search_radius: int = Field(ge=6, le=16)
    loot_permille: int = Field(ge=0, le=100)


class NpcRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    algorithm: Literal["npc-1"]
    camps: dict[str, CampDefinition]
    loot_priority: list[str] = Field(min_length=8, max_length=8)
    raids: RaidRules | None = None

    @model_validator(mode="after")
    def camp_kinds(self) -> "NpcRules":
        expected = {"raider_camp", "abandoned_depot", "automaton_site"}
        if "industrial_colossus" in self.camps:
            expected.add("industrial_colossus")
            if not self.camps["industrial_colossus"].cooperative or self.camps["industrial_colossus"].maximum_stage != 1:
                raise ValueError("Cooperative bosses require stable, nongrowing encounter forces")
        if set(self.camps) != expected or any(c.cooperative for k,c in self.camps.items() if k!="industrial_colossus"):
            raise ValueError("Missing NPC encounter archetypes")
        if len(set(self.loot_priority)) != 8:
            raise ValueError("Loot priority must include every resource once")
        return self
