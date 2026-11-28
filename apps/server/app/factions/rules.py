from pydantic import BaseModel, ConfigDict, Field, model_validator


class FactionCombat(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    armor_permille: int = Field(default=1000, ge=1000, le=1200)
    infantry_attack_permille: int = Field(default=1000, ge=1000, le=1200)
    morale_loss_permille: int = Field(default=1000, ge=800, le=1000)
    frost_resistance: int = Field(default=0, ge=0, le=20)


class FactionRules(FactionCombat):
    model_config = ConfigDict(extra="forbid", frozen=True)
    output_permille: dict[str, int] = Field(default_factory=dict)
    insulation_centi: int = Field(default=0, ge=-300, le=300)
    research_speed_permille: int = Field(default=0, ge=-200, le=200)
    recruitment_cost_permille: int = Field(default=0, ge=0, le=200)
    stationed_fuel_reduction_permille: int = Field(default=0, ge=0, le=200)
    mission_cargo_permille: int = Field(default=0, ge=0, le=250)
    mission_speed_permille: int = Field(default=0, ge=-200, le=200)
    mission_fuel_reduction_permille: int = Field(default=0, ge=0, le=200)
    frost_resistance: int = Field(default=0, ge=0, le=20)

    def combat(self) -> FactionCombat | None:
        profile = FactionCombat.model_validate({name: getattr(self, name) for name in FactionCombat.model_fields})
        return profile if profile != FactionCombat() else None

    @model_validator(mode="after")
    def bounded_outputs(self) -> "FactionRules":
        if any(not -200 <= value <= 200 for value in self.output_permille.values()):
            raise ValueError("Invalid faction production modifier")
        return self

    def unit_cost(self, base_milli: int) -> int:
        return (base_milli * (1000 + self.recruitment_cost_permille) + 999) // 1000

    def stationed_fuel(self, base_milli: int) -> int:
        return (base_milli * (1000 - self.stationed_fuel_reduction_permille) + 999) // 1000
