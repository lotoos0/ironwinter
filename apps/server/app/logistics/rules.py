"""Versioned physical track construction rules; inactive without a world snapshot."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class FriendlySupplyRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['friendly-supply-1']
    maximum_active_grants: int = Field(ge=1, le=500)


class FieldSupplyRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['field-supply-1']
    maximum_rendezvous_steps: int = Field(ge=1, le=64)
    maximum_wait_seconds: int = Field(ge=0, le=86400)
    maximum_goods_milli: int = Field(ge=1, le=1_000_000_000)
    friendly: FriendlySupplyRules | None = None


class RailRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['rail-1']
    facility: str
    edge_cost: dict[str, int]
    edge_seconds: int = Field(ge=60, le=86400)
    minimum_condition: int = Field(ge=1, le=1000)
    maximum_edges: int = Field(ge=1, le=4096)
    maximum_order_edges: int = Field(ge=1, le=64)
    repair_percent: int = Field(ge=1, le=100)
    maximum_grants: int = Field(default=32, ge=1, le=500)
    blocked_retry_seconds: int = Field(default=300, ge=60, le=3600)
