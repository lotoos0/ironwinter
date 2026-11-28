from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.exploration.mission_schemas import DispatchScout, MissionQuote
from app.worlds.schemas import Command
from app.outposts.operations import validate_goods

OutpostKind = Literal["mining", "oil", "military", "logistics", "research", "thermal"]


class FoundOutpost(DispatchScout):
    kind: OutpostKind
    name: str = Field(min_length=3, max_length=64, pattern=r"\S")


class FoundQuote(MissionQuote):
    kit_milli: dict[str, int]
    startup_milli: dict[str, int]
    personnel: int
    personnel_bulk_milli: int
    used_slots: int
    maximum_slots: int


class OutpostOrder(Command):
    army_id: UUID
    outpost_id: UUID
    operation: Literal["supply", "collect", "upgrade"]
    goods: dict[str, Annotated[int, Field(strict=True, ge=0, le=10**9)]] = Field(
        default_factory=dict, max_length=8
    )
    target_level: int | None = Field(default=None, strict=True, ge=2, le=20)

    @model_validator(mode="after")
    def cargo(self) -> "OutpostOrder":
        validate_goods(self.goods)
        if (
            self.operation == "supply"
            and not any(self.goods.values())
            or self.operation != "supply"
            and self.goods
            or (self.operation == "upgrade") != (self.target_level is not None)
        ):
            raise ValueError("Invalid remote operation cargo/level")
        return self


class OutpostOrderQuote(MissionQuote):
    outpost_id: UUID
    operation: Literal["supply", "collect", "upgrade"]
    goods_milli: dict[str, int]
    target_level: int | None


class OutpostView(BaseModel):
    id: UUID
    name: str
    kind: OutpostKind
    x: int
    y: int
    level: int
    maximum_level: int
    crew: int
    capacity_milli: int
    stocks_milli: dict[str, int]
    net_per_hour_milli: dict[str, int]
    protected_milli: dict[str, int]
    collectable_milli: dict[str, int]
    rations_permille: int
    heating_permille: int
    observed_us: int
    catching_up: bool
    upgrade_cost_milli: dict[str, int] | None
    supply_resources: list[str]
    research_speed_permille: int = 0
    research_support_per_level_permille: int = 0


class OutpostHistory(BaseModel):
    posts: list[OutpostView]
    used_slots: int
    maximum_slots: int
