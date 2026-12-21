"""Validated immutable world catalogs; old worlds load their database snapshot."""
import hashlib
import json
import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.combat.rules import MilitaryCatalog
from app.exploration.rules import ExplorationRules
from app.npc.rules import NpcRules
from app.outposts.rules import OutpostRules
from app.research.rules import ResearchRules
from app.factions.rules import FactionRules
from app.commanders.rules import CaptureRules, CommanderRules
from app.market.rules import MarketRules
from app.logistics.rules import FieldSupplyRules, RailRules
from app.diplomacy.rules import CityCombatRules, DiplomacyRules, InterceptionRules, ProtectionRules, RecoveryRules
from app.diplomacy.rules import AllianceRules, EscortRules, ReinforcementRules

RESOURCE_IDS = ("coal", "oil", "ore", "steel", "fuel", "food", "components", "credits")
SECTORS = ("heating", "food", "extraction", "industry", "civic", "construction")


class Recipe(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    inputs_per_hour: dict[str, int] = Field(default_factory=dict)
    outputs_per_hour: dict[str, int]


class BuildingEconomy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    sector: str
    recipe: Recipe | None = None
    power_demand: int = Field(default=0, ge=0, le=100)
    power_supply: int = Field(default=0, ge=0, le=1000)
    utility_coal_per_hour: int = Field(default=0, ge=0, le=2_000_000)
    storage_units: int = Field(default=0, ge=0, le=20000)
    housing_capacity: int = Field(default=0, ge=0, le=100)
    insulation_centi: int = Field(default=0, ge=0, le=3000)
    heating_bonus_centi: int = Field(default=0, ge=0, le=3000)
    cold_floor_permille: int = Field(default=0, ge=0, le=1000)
    power_floor_permille: int = Field(default=0, ge=0, le=1000)


class SurvivalRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    algorithm: str
    weather_algorithm: str
    food_per_person_hour: int = Field(ge=1, le=1000)
    tax_population_basis: int = Field(ge=1)
    workforce_percent: int = Field(ge=1, le=100)
    reserve_real_hours: int = Field(ge=1, le=72)
    generator_coal_base: int = Field(ge=1, le=1_000_000)
    generator_power_supply: int = Field(ge=1)
    generator_multipliers: list[int]
    heating_per_setting_centi: int = Field(ge=1)
    ring_loss_centi: int = Field(ge=0)
    maximum_local_heat_bonus_centi: int = Field(ge=0)
    emergency_shelter_centi: int = Field(ge=0)
    minimum_population: int = Field(ge=1)
    base_population_capacity: int = Field(ge=1)
    growth_people_milli_per_hour: int = Field(ge=0)
    loss_people_milli_per_hour: int = Field(ge=0)
    minimum_condition: int = Field(ge=1, le=1000)
    cold_wear_cap: int = Field(default=5, ge=0, le=10)
    thermal_refuge_on_cold: bool = False
    emergency_refuge_target_centi: int | None = Field(default=None, ge=0, le=2000)


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    cost: dict[str, int]
    seconds: int = Field(gt=0, le=86400)
    max_level: int = Field(ge=1, le=20)
    workforce: int = Field(ge=0, le=60)
    requires: dict[str, int]
    unique: bool
    economy: BuildingEconomy | None = None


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
    survival: SurvivalRules | None = None
    military: MilitaryCatalog | None = None
    exploration: ExplorationRules | None = None
    npc: NpcRules | None = None
    outposts: OutpostRules | None = None
    research: ResearchRules | None = None
    faction_rules: dict[str, FactionRules] = Field(default_factory=dict)
    commanders: CommanderRules | None = None
    market: MarketRules | None = None
    rail: RailRules | None = None
    field_supply: FieldSupplyRules | None = None
    protection: ProtectionRules | None = None
    diplomacy: DiplomacyRules | None = None
    recovery: RecoveryRules | None = None
    city_combat: CityCombatRules | None = None
    commander_capture: CaptureRules | None = None
    interception: InterceptionRules | None = None
    reinforcement: ReinforcementRules | None = None
    escort: EscortRules | None = None
    alliance: AllianceRules | None = None

    @model_validator(mode="after")
    def validate_references(self) -> "Catalog":
        if self.alliance is not None and self.diplomacy is None:
            raise ValueError('Alliances require diplomacy')
        if self.escort is not None and (self.interception is None or self.market is None):
            raise ValueError('Escort requires physical transport and protected field combat')
        if self.reinforcement is not None and self.city_combat is None:
            raise ValueError('Reinforcement requires physical city combat and diplomacy')
        if self.interception is not None and self.city_combat is None:
            raise ValueError('Interception requires complete physical PvP and protection')
        if self.commander_capture is not None and (self.city_combat is None or self.commanders is None):
            raise ValueError('Commander capture requires city combat and commanders')
        if self.city_combat is not None and self.recovery is None:
            raise ValueError('City combat requires complete versioned protection/recovery')
        if self.recovery is not None and (self.protection is None or self.diplomacy is None
                or self.npc is None or self.npc.raids is None):
            raise ValueError('Recovery requires player protection, diplomacy and actual city raids')
        if self.diplomacy is not None and self.protection is None:
            raise ValueError('Diplomacy requires versioned player protection')
        if self.protection is not None and (self.military is None or self.exploration is None or self.npc is None):
            raise ValueError('Player protection requires military missions and the shared world timeline')
        if self.field_supply is not None and (self.exploration is None or self.military is None
                or self.npc is None or self.survival is None):
            raise ValueError('Field supply requires physical missions and the shared world timeline')
        if self.rail is not None:
            facility = self.buildings.get(self.rail.facility)
            if (self.npc is None or self.exploration is None or facility is None
                    or not facility.unique or facility.workforce < 1 or facility.economy is None
                    or facility.economy.sector != 'civic' or facility.economy.power_demand < 1
                    or not self.rail.edge_cost or not set(self.rail.edge_cost) <= set(RESOURCE_IDS)
                    or any(type(v) is not int or not 1 <= v <= 10000 for v in self.rail.edge_cost.values())
                    or self.rail.maximum_order_edges > self.rail.maximum_edges):
                raise ValueError('Rail requires valid paid infrastructure and an operating unique civic facility')
        if self.market is not None:
            facility = self.buildings.get(self.market.facility)
            if (self.npc is None or facility is None or not facility.unique
                    or facility.workforce < 1 or facility.economy is None
                    or facility.economy.sector != 'civic' or facility.economy.power_demand < 1):
                raise ValueError('Market requires shared world events and an operating unique civic facility')
        if (set(self.starting_resources) != set(RESOURCE_IDS) or len(self.factions) != 4
                or len(set(self.factions)) != 4 or not {"generator", "command_center"} <= set(self.buildings)):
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
                    if parent not in self.buildings or not 1 <= level <= self.buildings[parent].max_level:
                        raise ValueError("Invalid prerequisite")
                    if parent in visited:
                        raise ValueError("Cyclic building prerequisites")
                    visited.add(parent)
                    visit(parent)
                    visited.remove(parent)
            visit(name)
            if definition.economy:
                economy = definition.economy
                if economy.sector not in SECTORS:
                    raise ValueError("Unknown workforce sector")
                if economy.recipe:
                    recipe = economy.recipe
                    if not recipe.outputs_per_hour or set(recipe.inputs_per_hour) & set(recipe.outputs_per_hour):
                        raise ValueError("Invalid production recipe")
                    for resource, amount in {**recipe.inputs_per_hour, **recipe.outputs_per_hour}.items():
                        if resource not in RESOURCE_IDS or not 1 <= amount <= 2_000_000:
                            raise ValueError("Invalid production quantity")
        if self.survival:
            if self.survival.algorithm != "survival-1" or self.survival.weather_algorithm != "weather-1":
                raise ValueError("Unsupported survival algorithm")
            if len(self.survival.generator_multipliers) != 5 or any(
                multiplier <= 0 for multiplier in self.survival.generator_multipliers
            ):
                raise ValueError("Invalid generator power table")
            if any(definition.economy is None for definition in self.buildings.values()):
                raise ValueError("Missing building economy")
            edges: dict[str, set[str]] = {r: set() for r in RESOURCE_IDS}
            for definition in self.buildings.values():
                if definition.economy and definition.economy.recipe:
                    for source in definition.economy.recipe.inputs_per_hour:
                        edges[source].update(definition.economy.recipe.outputs_per_hour)

            def visit_resource(resource: str, path: set[str]) -> None:
                if resource in path:
                    raise ValueError("Cyclic production recipes")
                for target in edges[resource]:
                    visit_resource(target, path | {resource})

            for resource in RESOURCE_IDS:
                visit_resource(resource, set())
        if self.military:
            if self.survival is None:
                raise ValueError("Military rules require survival rules")
            for unit in self.military.units.values():
                if (unit.facility not in self.buildings or not set(unit.cost) <= set(RESOURCE_IDS)
                        or any(amount < 0 for amount in unit.cost.values())
                        or not unit.cost or unit.requires.get(unit.facility, 0) < 1):
                    raise ValueError("Invalid recruitment definition")
                for building, level in unit.requires.items():
                    if building not in self.buildings or not 1 <= level <= self.buildings[building].max_level:
                        raise ValueError("Invalid unit prerequisite")
            if not set(self.military.defenses) <= set(self.buildings):
                raise ValueError("Unknown defensive building")
        if self.exploration is not None and self.military is None:
            raise ValueError("Exploration requires military and survival rules")
        if self.npc is not None:
            if self.exploration is None or self.military is None or set(self.npc.loot_priority) != set(RESOURCE_IDS):
                raise ValueError("NPC rules require exploration and every resource priority")
            for camp in self.npc.camps.values():
                if (not set(camp.units) <= set(self.military.units) or not set(camp.growth_units) <= set(self.military.units)
                        or not set(camp.loot) <= set(RESOURCE_IDS)):
                    raise ValueError("Unknown NPC unit/resource reference")
        if self.outposts is not None:
            if self.npc is None:
                raise ValueError("Outposts require the shared NPC event timeline")
            for outpost_definition in self.outposts.definitions.values():
                for quantities in (outpost_definition.cost, outpost_definition.inputs_per_hour,
                                   outpost_definition.outputs_per_hour):
                    if not set(quantities) <= set(RESOURCE_IDS):
                        raise ValueError("Unknown outpost resource reference")
        if self.research is not None:
            if self.military is None or self.research.facility not in self.buildings:
                raise ValueError("Research requires a real facility and military rules")
            for technology in self.research.technologies.values():
                if (not set(technology.cost) <= set(RESOURCE_IDS)
                        or not set(technology.output_permille) <= set(RESOURCE_IDS)
                        or not set(technology.unlock_units) <= set(self.military.units)
                        or not set(technology.unlock_buildings) <= set(self.buildings)
                        or technology.facility_level > self.buildings[self.research.facility].max_level
                        or technology.faction is not None and technology.faction not in self.factions):
                    raise ValueError("Invalid technology reference")
                if any(self.military.units[unit].faction not in {None, technology.faction}
                       for unit in technology.unlock_units):
                    raise ValueError("Technology cannot unlock a foreign faction unit")
            bootstrap = {"generator", "command_center", self.research.facility}
            pending = list(bootstrap)
            while pending:
                for prerequisite in self.buildings[pending.pop()].requires:
                    if prerequisite not in bootstrap:
                        bootstrap.add(prerequisite)
                        pending.append(prerequisite)
            for technology in self.research.technologies.values():
                if (set(technology.unlock_buildings) & bootstrap
                        or technology.unlock_buildings and technology.faction is not None):
                    raise ValueError("Building research cannot lock bootstrap infrastructure or shared buildings behind a faction")
        if self.faction_rules:
            if self.research is None or set(self.faction_rules) != set(self.factions):
                raise ValueError("Faction effects require research and all four factions")
            if any(not set(profile.output_permille) <= set(RESOURCE_IDS) for profile in self.faction_rules.values()):
                raise ValueError("Unknown faction production resource")
        if self.outposts and self.outposts.definitions["research"].research_speed_permille and self.research is None:
            raise ValueError("Research support requires active research rules")
        if self.commanders is not None:
            if self.military is None or self.research is None or "workshop" not in self.buildings:
                raise ValueError("Commanders require military, research and physical workshop rules")
            if any(item.technology is not None and item.technology not in self.research.technologies
                   for item in self.commanders.equipment.values()):
                raise ValueError("Unknown equipment research prerequisite")
            for special in self.commanders.special_commanders.values():
                if (not set(special.technologies) <= set(self.research.technologies)
                        or any(self.research.technologies[t].faction is not None for t in special.technologies)
                        or self.npc is None
                        or special.expedition_kinds > sum(not c.cooperative for c in self.npc.camps.values())):
                    raise ValueError("Invalid special commander unlock references")
            if self.commanders.expedition_loot and (self.npc is None or any(
                kind not in self.npc.camps or self.npc.camps[kind].cooperative
                or any(drop.minimum_stage > self.npc.camps[kind].maximum_stage for drop in drops)
                for kind, drops in self.commanders.expedition_loot.items())):
                raise ValueError("Equipment drops require valid noncooperative camps")
        return self

    def faction_profile(self, faction: str | None) -> FactionRules:
        if not self.faction_rules:
            return FactionRules()
        if faction not in self.faction_rules:
            raise ValueError("Missing or unknown city faction")
        assert faction is not None
        return self.faction_rules[faction]


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def load_catalog(version: str = "foundation-1") -> Catalog:
    filename = {"foundation-1": "catalog-v1.json", "survival-1": "catalog-v2.json",
                "military-1": "catalog-v3.json", "exploration-1": "catalog-v4.json", "frontier-1": "catalog-v5.json",
                "raids-1": "catalog-v6.json", "expeditions-1": "catalog-v7.json", "outposts-1": "catalog-v8.json",
                "research-1": "catalog-v9.json", "research-2": "catalog-v10.json", "research-3": "catalog-v11.json", "factions-1": "catalog-v12.json", "research-posts-1": "catalog-v13.json", "commanders-1": "catalog-v14.json", "equipment-1": "catalog-v15.json", "special-commanders-1": "catalog-v16.json", "building-research-1": "catalog-v17.json", "civic-progression-1": "catalog-v18.json", "market-1": "catalog-v19.json", "rail-1": "catalog-v20.json", "field-supply-1": "catalog-v21.json", "friendly-supply-1": "catalog-v22.json", "protection-1": "catalog-v23.json", "diplomacy-1": "catalog-v24.json", "recovery-1": "catalog-v25.json", "city-combat-1": "catalog-v26.json", "commander-capture-1": "catalog-v27.json", "interception-1": "catalog-v28.json",
                "support-1": "catalog-v29.json", "alliance-1": "catalog-v30.json", "multiplayer-1": "catalog-v31.json"}.get(version)
    if filename is None:
        raise ValueError("Unsupported catalog version")
    override = os.environ.get("CATALOG_PATH")
    path = Path(override) if override is not None else Path("game-data") / filename
    if override is None and not path.exists():
        path = Path(__file__).resolve().parents[3] / "game-data" / filename
    catalog = Catalog.model_validate_json(path.read_text(encoding="utf-8"))
    if catalog.version != version:
        raise ValueError("Catalog version does not match the selected ruleset")
    if (catalog.alliance is not None) != (version in {"alliance-1", "multiplayer-1"}):
        raise ValueError("Alliance policy does not match the selected ruleset")
    # Check authored sources only. Existing worlds replay their frozen data.
    support = version in {"support-1", "alliance-1", "multiplayer-1"}
    if (catalog.escort is not None) != support or (catalog.reinforcement is not None) != support:
        raise ValueError("Support policies do not match the selected ruleset")
    return catalog


def catalog_id(catalog: Catalog) -> str:
    return hashlib.sha256(canonical(catalog.model_dump(exclude_unset=True)).encode()).hexdigest()


def scaled(base: int, level: int, numerator: int, denominator: int = 100) -> int:
    """Half-up integer rounding; no binary floating point in gameplay quantities."""
    divisor = denominator ** (level - 1)
    value = base * numerator ** (level - 1)
    if not 1 <= level <= 20:
        raise ValueError("Invalid level")
    return int((2 * value + divisor) // (2 * divisor))
