"""Bounded commander content; no client-authored bonuses or paid candidate rolls."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ATTRIBUTES = ("warfare", "engineering", "logistics", "leadership", "survival", "intelligence")
SLOTS = ("armor", "weapon", "helmet", "radio", "medal", "equipment")
RARITIES = ("common", "uncommon", "rare", "epic", "legendary", "mythic")
Attribute = Literal["warfare", "engineering", "logistics", "leadership", "survival", "intelligence"]
Slot = Literal["armor", "weapon", "helmet", "radio", "medal", "equipment"]
Rarity = Literal["common", "uncommon", "rare", "epic", "legendary", "mythic"]
Role = Literal["army", "industry", "research"]


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Skill(Rule):
    attribute: Attribute
    required_level: int = Field(ge=1, le=50)
    maximum_rank: int = Field(ge=1, le=5)
    points_per_rank: int = Field(ge=1, le=5)


class Equipment(Rule):
    slot: Slot
    rarity: Rarity
    attributes: dict[str, int]
    cost: dict[str, int]
    technology: str | None = None

    @model_validator(mode="after")
    def bounded(self) -> "Equipment":
        if (not self.attributes or not set(self.attributes) <= set(ATTRIBUTES)
                or any(type(v) is not int or not 1 <= v <= 20 for v in self.attributes.values())
                or not self.cost or not set(self.cost) <= {"coal", "oil", "ore", "steel", "fuel", "food", "components", "credits"}
                or any(type(v) is not int or not 1 <= v <= 100000 for v in self.cost.values())):
            raise ValueError("Invalid equipment attributes or physical crafting cost")
        return self


class CommanderRules(Rule):
    algorithm: Literal["commanders-1"] = "commanders-1"
    rotation_hours: int = Field(default=24, ge=1, le=168)
    candidate_slots: int = Field(default=3, ge=1, le=5)
    roster_limit: int = Field(default=12, ge=1, le=50)
    maximum_level: int = Field(default=50, ge=2, le=50)
    recovery_hours: int = Field(default=6, ge=1, le=24)
    release_hours: int = Field(default=24, ge=1, le=72)
    skills: dict[str, Skill]
    equipment: dict[str, Equipment]

    @model_validator(mode="after")
    def validate_content(self) -> "CommanderRules":
        if (not 1 <= len(self.skills) <= 24 or not 6 <= len(self.equipment) <= 100
                or {s.attribute for s in self.skills.values()} != set(ATTRIBUTES)
                or {e.slot for e in self.equipment.values()} != set(SLOTS)
                or any(skill.required_level > self.maximum_level for skill in self.skills.values())):
            raise ValueError("Incomplete commander skills/equipment")
        return self
