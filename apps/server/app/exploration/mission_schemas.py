from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.exploration.schemas import Position
from app.worlds.schemas import Command


class DispatchScout(Command):
    army_id: UUID
    x: int = Field(strict=True, ge=0, le=255)
    y: int = Field(strict=True, ge=0, le=255)


class MissionQuote(BaseModel):
    army_id: UUID
    target: Position
    duration_us: int
    outward_us: int
    cost: dict[str, int]
    cargo_milli: int
    vision: int
    speed: int


class MissionView(BaseModel):
    id: UUID
    army_id: UUID
    army_name: str
    kind: Literal["scout"]
    status: Literal["outbound", "returning", "completed"]
    target: Position
    position: Position
    started_us: int
    next_due_us: int
    return_us: int
    observed_us: int
    step: int
    total_steps: int
    catching_up: bool
    supplies_milli: dict[str, int]
    reserved_milli: dict[str, int]
    returned_milli: dict[str, int]
