"""Versioned combat and recruitment content; integer gameplay quantities only."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

UnitClass = Literal["soft", "hard", "air", "structure"]
Role = Literal["infantry", "vehicle", "artillery", "aircraft", "support", "rail", "fortification"]
ROLES = ("infantry", "vehicle", "artillery", "aircraft", "support", "rail", "fortification")
CLASSES = ("soft", "hard", "air", "structure")


class CombatProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    unit_class: UnitClass
    role: Role
    hp: int = Field(ge=1, le=1_000_000)
    soft_attack: int = Field(ge=0, le=1_000_000)
    hard_attack: int = Field(ge=0, le=1_000_000)
    air_attack: int = Field(ge=0, le=1_000_000)
    siege_attack: int = Field(ge=0, le=1_000_000)
    armor: int = Field(ge=0, le=10000)
    penetration: int = Field(ge=0, le=10000)
    speed: int = Field(ge=1, le=500)
    range: int = Field(ge=1, le=12)
    recon: int = Field(ge=0, le=1000)
    frost_resistance: int = Field(ge=0, le=100)
    cargo: int = Field(ge=0, le=100000)
    counters: dict[str, int] = Field(default_factory=dict)
    target_weights: dict[str, int] = Field(default_factory=lambda: dict.fromkeys(CLASSES, 1000))

    @model_validator(mode="after")
    def combat_references(self) -> "CombatProfile":
        if (not set(self.counters) <= set(ROLES) or any(not 500 <= value <= 2000 for value in self.counters.values())
                or set(self.target_weights) != set(CLASSES)
                or any(not 0 <= value <= 10000 for value in self.target_weights.values())):
            raise ValueError("Invalid combat counters/target weights")
        return self


class UnitDefinition(CombatProfile):
    cost: dict[str, int]
    seconds: int = Field(ge=1, le=86400)
    manpower: int = Field(ge=1, le=50)
    training_workers: int = Field(ge=1, le=20)
    food_per_hour: int = Field(ge=0, le=100000)
    fuel_per_hour: int = Field(ge=0, le=100000)
    tier: int = Field(ge=1, le=3)
    facility: str
    requires: dict[str, int]
    faction: Literal["black_oil", "iron_rail", "eternal_flame", "foundry"] | None = None
    movement: Literal["land", "air", "rail"] = "land"


class TerrainRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    attack_by_role: dict[str, int]
    incoming_by_class: dict[str, int]

    @model_validator(mode="after")
    def bounded_modifiers(self) -> "TerrainRules":
        if (set(self.attack_by_role) != set(ROLES) or set(self.incoming_by_class) != set(CLASSES)
                or any(not 500 <= value <= 1500 for value in (*self.attack_by_role.values(), *self.incoming_by_class.values()))):
            raise ValueError("Invalid terrain modifiers")
        return self


class CombatRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    algorithm: Literal["combat-1"] = "combat-1"
    maximum_rounds: int = Field(default=12, ge=1, le=12)
    retreat_morale: int = Field(default=250, ge=1, le=500)
    variance_permille: int = Field(default=50, ge=0, le=50)
    armor_floor_permille: int = Field(default=150, ge=100, le=1000)
    ranged_volley_permille: int = Field(default=500, ge=1, le=1000)
    terrains: dict[str, TerrainRules]


class MilitaryCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Literal["military-1"] = "military-1"
    units: dict[str, UnitDefinition]
    defenses: dict[str, CombatProfile]
    combat: CombatRules

    @model_validator(mode="after")
    def unique_profiles(self) -> "MilitaryCatalog":
        if not self.units or set(self.units) & set(self.defenses) or not self.combat.terrains:
            raise ValueError("Invalid military catalog")
        if any(profile.unit_class != "structure" for profile in self.defenses.values()):
            raise ValueError("Defense profile must be a structure")
        return self
