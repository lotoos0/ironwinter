from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from app.factions.rules import FactionRules
from app.logistics.rules import FieldSupplyRules
from app.diplomacy.rules import CityCombatRules, DiplomacyRules, InterceptionRules, ReinforcementRules
from app.commanders.rules import CaptureRules
from app.season_clock import Phase


class SeasonView(BaseModel):
    start_us: int
    end_us: int
    game_us: int
    days: int
    phase: Phase | None
    successor_id: UUID | None
    archived: bool


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: int | None = Field(default=None, ge=0)


class CreateWorld(Command):
    name: str = Field(min_length=3, max_length=64, pattern=r"\S")
    speed: Literal[1, 5, 10] = 1
    mode: Literal["public", "development"] = "public"
    reason: str = Field(min_length=8, max_length=300)
    seed: str | None = Field(default=None, pattern=r"^[0-9]{1,19}$")
    manual_clock: bool = Field(default=False, strict=True)
    ruleset: Literal["foundation-1", "survival-1", "military-1", "exploration-1", "frontier-1", "raids-1", "expeditions-1", "outposts-1", "research-1", "research-2", "research-3", "factions-1", "research-posts-1", "commanders-1", "equipment-1", "special-commanders-1", "building-research-1", "civic-progression-1", "market-1", "rail-1", "field-supply-1", "friendly-supply-1", "diplomacy-1", "city-combat-1", "commander-capture-1", "interception-1", "support-1", "alliance-1", "multiplayer-1"] = "civic-progression-1"
    season_days: int | None = Field(default=None, strict=True, ge=90, le=180)

    @field_validator("season_days")
    @classmethod
    def validate_season(cls, value: int | None, info: ValidationInfo) -> int | None:
        if value is not None and info.data.get("mode") != "development" and info.data.get("ruleset") != "multiplayer-1":
            raise ValueError("Public seasons require multiplayer-1")
        return value

    @field_validator("manual_clock")
    @classmethod
    def development_clock(cls, value: bool, info: ValidationInfo) -> bool:
        if value and info.data.get("mode") != "development":
            raise ValueError("A manual clock requires a development world")
        return value

    @field_validator("seed")
    @classmethod
    def development_seed(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is not None and (info.data.get("mode") != "development" or int(value) >= 2**63):
            raise ValueError("A scenario seed must be in the signed 63-bit range and requires a development world")
        return value

    @field_validator("ruleset")
    @classmethod
    def support_requires_development(cls, value: str, info: ValidationInfo) -> str:
        if value in {"support-1", "alliance-1"} and info.data.get("mode") != "development":
            raise ValueError(f"{value} requires a development world")
        return value


class JoinWorld(Command):
    faction: Literal["black_oil", "iron_rail", "eternal_flame", "foundry"]
    city_name: str = Field(min_length=3, max_length=64, pattern=r"\S")


class ConstructionCommand(Command):
    plot: int = Field(ge=0, le=11)
    building: str = Field(min_length=1, max_length=40)


class ClockView(BaseModel):
    game_us: int
    server_time: str
    speed: int
    paused: bool
    revision: int


class WorldView(BaseModel):
    id: UUID
    name: str
    mode: str
    joined: bool
    catalog_id: str
    speed: int


class CommandResult(BaseModel):
    world_id: UUID
    clock: ClockView
    result: dict[str, Any]


class JobView(BaseModel):
    id: UUID
    plot: int
    building: str
    target_level: int
    started_us: int
    due_us: int
    status: str
    cost: dict[str, int]
    kind: str = "construction"
    remaining_work_us: int | None = None
    paused_reason: str | None = None


class Quote(BaseModel):
    building: str
    target_level: int
    cost: dict[str, int]
    duration_us: int
    research_requirement: str | None = None
    research_unlocked: bool = True


class PlotView(BaseModel):
    number: int
    ring: int
    building: str | None
    level: int
    unlocked: bool
    quotes: list[Quote]
    condition: int = 1000
    temperature_centi: int | None = None
    workers: int = 0
    repair_quote: Quote | None = None


class ResourceFlowView(BaseModel):
    gross_per_hour: int
    consumed_per_hour: int
    net_per_hour: int
    reserved: int
    total: int
    depletion_us: int | None


class ForecastView(BaseModel):
    game_us: int
    low: int
    high: int


class SurvivalView(BaseModel):
    simulated_us: int
    region: int
    temperature: int
    weather: str
    forecast: list[ForecastView]
    morale: int
    stability: int
    setting: int
    effective_setting: int
    automation: bool
    emergency: bool
    reserve_hours: int
    core_temperature_centi: int
    power_available: int
    power_demand: int
    priorities: list[str]
    sector_workers: dict[str, int]
    resources: dict[str, ResourceFlowView]


class CityView(BaseModel):
    id: UUID
    name: str
    world: WorldView
    clock: ClockView
    faction: str
    faction_effects: FactionRules | None = None
    population: int
    workforce: int
    construction_workers: int
    construction_capacity: int
    quantity_scale: int
    balances: dict[str, int]
    capacity: int
    cancel_refund_percent: int
    plots: list[PlotView]
    jobs: list[JobView]
    catching_up: bool
    survival: SurvivalView | None = None
    research_available: bool = False
    commanders_available: bool = False
    market_available: bool = False
    rail_available: bool = False
    field_supply_available: bool = False
    field_supply_rules: FieldSupplyRules | None = None
    diplomacy_available: bool = False
    diplomacy_rules: DiplomacyRules | None = None
    city_combat_available: bool = False
    city_combat_rules: CityCombatRules | None = None
    interception_available: bool = False
    interception_rules: InterceptionRules | None = None
    reinforcement_available: bool = False
    escort_available: bool = False
    alliance_available: bool = False
    reinforcement_rules: ReinforcementRules | None = None
    commander_capture_available: bool = False
    commander_capture_rules: CaptureRules | None = None
    military_available: bool = False
    exploration_available: bool = False
    outposts_available: bool = False


class LedgerView(BaseModel):
    id: UUID
    resource: str
    delta: int
    reason: str
    game_us: int
    correlation_id: UUID
