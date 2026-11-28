from uuid import UUID

from pydantic import BaseModel, Field

from app.research.rules import Technology
from app.worlds.schemas import ClockView, Command


class StartResearch(Command):
    technology: str = Field(min_length=1, max_length=40)


class ResearchOption(BaseModel):
    technology: str
    definition: Technology
    status: str
    blocked_reason: str | None
    cost: dict[str, int]
    duration_us: int


class ResearchJob(BaseModel):
    id: UUID
    technology: str
    status: str
    remaining_work_us: int
    paused_reason: str | None
    due_us: int | None


class ResearchView(BaseModel):
    clock: ClockView
    simulated_us: int
    catching_up: bool
    quantity_scale: int
    facility: str
    facility_level: int
    cancel_refund_percent: int
    output_bonuses: dict[str, int]
    modifiers: dict[str, int]
    research_support_enabled: bool
    research_support_permille: int
    options: list[ResearchOption]
    jobs: list[ResearchJob]
