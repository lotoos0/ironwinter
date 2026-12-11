from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from app.exploration.mission_schemas import MissionQuote
from app.worlds.schemas import Command


class DispatchSupply(Command):
    army_id: UUID
    recipient_id: UUID
    goods: dict[Literal['food', 'fuel'], Annotated[int, Field(strict=True, ge=0, le=1_000_000_000)]]

    @model_validator(mode='after')
    def positive_goods(self) -> 'DispatchSupply':
        if not 0 < sum(self.goods.values()) <= 1_000_000_000:
            raise ValueError('Supply delivery requires food or fuel')
        return self


class SupplyQuote(MissionQuote):
    recipient_phase: Literal['moving', 'patrol', 'reinforcement'] = 'moving'
    reinforcement_expires_us: int | None = None
    patrol_expires_us: int | None = None
    recipient_id: UUID
    recipient_step: int
    meeting_us: int
    goods_milli: dict[str, int]
