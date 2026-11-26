from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: int | None = Field(default=None, ge=0)


class CreateWorld(Command):
    name: str = Field(min_length=3, max_length=64, pattern=r"\S")
    speed: Literal[1, 5, 10] = 1
    mode: Literal["public", "development"] = "public"
    reason: str = Field(min_length=8, max_length=300)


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


class Quote(BaseModel):
    building: str
    target_level: int
    cost: dict[str, int]
    duration_us: int


class PlotView(BaseModel):
    number: int
    ring: int
    building: str | None
    level: int
    unlocked: bool
    quotes: list[Quote]


class CityView(BaseModel):
    id: UUID
    name: str
    world: WorldView
    clock: ClockView
    faction: str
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


class LedgerView(BaseModel):
    id: UUID
    resource: str
    delta: int
    reason: str
    game_us: int
    correlation_id: UUID
