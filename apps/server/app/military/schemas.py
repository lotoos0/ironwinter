from uuid import UUID

from pydantic import BaseModel, Field

from app.combat.rules import UnitDefinition
from app.worlds.schemas import ClockView, Command


class RecruitCommand(Command):
    plot: int = Field(ge=0, le=11)
    unit: str = Field(min_length=1, max_length=40)
    count: int = Field(strict=True, ge=1, le=1000)


class CreateArmy(Command):
    name: str = Field(min_length=3, max_length=64, pattern=r"\S")


class TransferUnits(Command):
    source_id: UUID
    target_id: UUID
    unit: str = Field(min_length=1, max_length=40)
    count: int = Field(strict=True, ge=1, le=1000000)


class DemobilizeUnits(Command):
    army_id: UUID
    unit: str = Field(min_length=1, max_length=40)
    count: int = Field(strict=True, ge=1, le=1000000)


class StackView(BaseModel):
    unit: str
    count: int
    wound_milli: int


class ArmyView(BaseModel):
    id: UUID
    name: str
    kind: str
    status: str
    units: list[StackView]


class TrainingView(BaseModel):
    id: UUID
    plot: int
    unit: str
    count: int
    status: str
    started_us: int
    due_us: int | None
    remaining_work_us: int
    paused_reason: str | None
    cost: dict[str, int]


class RecruitOption(BaseModel):
    unit: str
    definition: UnitDefinition
    research_requirement: str | None = None
    research_unlocked: bool = True
    unit_cost: dict[str, int]
    faction_unlocked: bool
    eligible_plots: list[int]


class MilitaryView(BaseModel):
    city_id: UUID
    clock: ClockView
    simulated_us: int
    mobilized: int
    available_manpower: int
    supply_permille: int
    food_per_hour: int
    fuel_per_hour: int
    quantity_scale: int
    balances: dict[str, int]
    armies: list[ArmyView]
    training: list[TrainingView]
    catalog: list[RecruitOption]
    catching_up: bool
    army_limit: int
