"""Research DAG and bounded integer effects, independent of player controllers."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Modifier = Literal["generator_coal_reduction_permille", "utility_coal_reduction_permille",
                   "insulation_centi", "research_speed_permille", "mission_cargo_permille",
                   "mission_fuel_reduction_permille", "mission_speed_permille",
                   "mission_vision_tiles", "mission_frost_resistance"]
MODIFIER_CAPS: dict[Modifier, int] = {
    "generator_coal_reduction_permille": 300,
    "utility_coal_reduction_permille": 300,
    "insulation_centi": 600,
    "research_speed_permille": 500,
    "mission_cargo_permille": 500,
    "mission_fuel_reduction_permille": 300,
    "mission_speed_permille": 300,
    "mission_vision_tiles": 2,
    "mission_frost_resistance": 20,
}


class Technology(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    branch: Literal["industrial", "thermal", "military", "logistics", "science", "intelligence"]
    requires: list[str] = Field(default_factory=list, max_length=8)
    facility_level: int = Field(ge=1, le=20)
    cost: dict[str, int]
    seconds: int = Field(ge=60, le=604800)
    faction: str | None = None
    output_permille: dict[str, int] = Field(default_factory=dict)
    unlock_units: list[str] = Field(default_factory=list)
    unlock_buildings: list[str] = Field(default_factory=list, max_length=30)
    modifiers: dict[Modifier, int] = Field(default_factory=dict)


class ResearchRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    algorithm: Literal["research-1"]
    facility: str
    output_cap_permille: int = Field(ge=1, le=1000)
    technologies: dict[str, Technology] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def dag(self) -> "ResearchRules":
        for name, node in self.technologies.items():
            if (not name.isascii() or not name.replace("_", "").isalnum() or len(name) > 40
                    or not node.cost or any(v <= 0 for v in node.cost.values())
                    or any(not 1 <= v <= self.output_cap_permille for v in node.output_permille.values())
                    or any(not 1 <= value <= MODIFIER_CAPS[key] for key, value in node.modifiers.items())
                    or not (node.output_permille or node.unlock_units or node.unlock_buildings or node.modifiers)
                    or len(set(node.requires)) != len(node.requires)
                    or len(set(node.unlock_units)) != len(node.unlock_units)
                    or len(set(node.unlock_buildings)) != len(node.unlock_buildings)):
                raise ValueError("Invalid technology definition")
            visited: set[str] = set()

            def visit(identifier: str, path: set[str]) -> None:
                if identifier in path:
                    raise ValueError("Cyclic technology prerequisites")
                if identifier not in self.technologies:
                    raise ValueError("Unknown technology prerequisite")
                if identifier in visited:
                    return
                parent = self.technologies[identifier]
                if parent.faction is not None and parent.faction != node.faction:
                    raise ValueError("Inaccessible faction prerequisite")
                for required in parent.requires:
                    visit(required, path | {identifier})
                visited.add(identifier)

            visit(name, set())
        units = [unit for node in self.technologies.values() for unit in node.unlock_units]
        if len(units) != len(set(units)):
            raise ValueError("Ambiguous unit technology unlock")
        buildings = [building for node in self.technologies.values() for building in node.unlock_buildings]
        if len(buildings) != len(set(buildings)):
            raise ValueError("Ambiguous building technology unlock")
        return self

    def building_requirement(self, building: str) -> str | None:
        return next((name for name, node in self.technologies.items() if building in node.unlock_buildings), None)

    def output_bonus(self, completed: list[str], resource: str) -> int:
        if len(set(completed)) != len(completed) or not set(completed) <= self.technologies.keys():
            raise ValueError("Invalid completed technologies")
        return min(self.output_cap_permille,
                   sum(self.technologies[name].output_permille.get(resource, 0) for name in completed))

    def unit_requirement(self, unit: str) -> str | None:
        return next((name for name, node in self.technologies.items() if unit in node.unlock_units), None)

    def modifier(self, completed: list[str], modifier: Modifier) -> int:
        if len(set(completed)) != len(completed) or not set(completed) <= self.technologies.keys():
            raise ValueError("Invalid completed technologies")
        return min(MODIFIER_CAPS[modifier],
                   sum(self.technologies[name].modifiers.get(modifier, 0) for name in completed))
