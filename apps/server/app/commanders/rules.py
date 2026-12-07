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


class CaptureRules(Rule):
    algorithm: Literal['commander-capture-1']
    release_real_hours: int = Field(ge=1, le=72)
    ransom_credits_per_level: int = Field(ge=1, le=100000)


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
    cargo_milli: int = Field(default=1000, ge=1000, le=100000)

    @model_validator(mode="after")
    def bounded(self) -> "Equipment":
        if (not self.attributes or not set(self.attributes) <= set(ATTRIBUTES)
                or any(type(v) is not int or not 1 <= v <= 20 for v in self.attributes.values())
                or not self.cost or not set(self.cost) <= {"coal", "oil", "ore", "steel", "fuel", "food", "components", "credits"}
                or any(type(v) is not int or not 1 <= v <= 100000 for v in self.cost.values())):
            raise ValueError("Invalid equipment attributes or physical crafting cost")
        return self


class EquipmentDrop(Rule):
    item: str = Field(min_length=1, max_length=40)
    quantity: int = Field(default=1, ge=1, le=10)
    chance_permille: int = Field(ge=1, le=1000)
    minimum_stage: int = Field(default=1, ge=1, le=10)


class SpecialCommander(Rule):
    rarity: Literal["legendary", "mythic"]
    attributes: dict[str, int]
    credits: int = Field(ge=1, le=100000)
    technologies: list[str] = Field(min_length=1, max_length=8)
    expedition_kinds: int = Field(ge=1, le=10)

    @model_validator(mode="after")
    def bounded(self) -> "SpecialCommander":
        if (set(self.attributes) != set(ATTRIBUTES)
                or any(type(v) is not int or not 1 <= v <= 30 for v in self.attributes.values())
                or len(set(self.technologies)) != len(self.technologies)):
            raise ValueError("Invalid special commander attributes/prerequisites")
        return self


class CivicRewards(Rule):
    research_xp: int = Field(ge=1, le=250)
    crafting_xp: int = Field(ge=1, le=100)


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
    expedition_loot: dict[str, list[EquipmentDrop]] = Field(default_factory=dict)
    special_commanders: dict[str, SpecialCommander] = Field(default_factory=dict, max_length=12)
    civic_rewards: CivicRewards | None = None

    @model_validator(mode="after")
    def validate_content(self) -> "CommanderRules":
        if (not 1 <= len(self.skills) <= 24 or not 6 <= len(self.equipment) <= 100
                or {s.attribute for s in self.skills.values()} != set(ATTRIBUTES)
                or {e.slot for e in self.equipment.values()} != set(SLOTS)
                or any(skill.required_level > self.maximum_level for skill in self.skills.values())):
            raise ValueError("Incomplete commander skills/equipment")
        if any(not name or len(name) > 40 or not name.replace("_", "").isalnum()
               for name in self.special_commanders):
            raise ValueError("Invalid special commander name")
        if any(not 1 <= len(drops) <= 8 or any(drop.item not in self.equipment for drop in drops)
               for drops in self.expedition_loot.values()):
            raise ValueError("Invalid expedition equipment drop reference")
        return self
