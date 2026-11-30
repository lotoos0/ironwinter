"""Versioned capacity and operating facility requirements for physical trade."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MarketRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['market-1']
    facility: str
    offers_per_level: int = Field(ge=1, le=20)
    maximum_offers: int = Field(ge=1, le=100)
    maximum_orders: int = Field(ge=1, le=100)
    goods_per_level: int = Field(ge=1, le=20000)
