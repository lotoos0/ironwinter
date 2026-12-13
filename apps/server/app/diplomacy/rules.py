"""Versioned multiplayer protection rules, inactive without an explicit snapshot."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ProtectionRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['protection-1']
    beginner_real_hours: int = Field(ge=1, le=720)
    recovery_real_hours: int = Field(ge=1, le=720)


class DiplomacyRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['diplomacy-1']
    maximum_pending_proposals: int = Field(ge=1, le=100)


class AllianceRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['alliance-1']
    maximum_members: int = Field(ge=2, le=50)


class RecoveryRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['recovery-1']
    minimum_lost_hp_permille: int = Field(ge=1, le=1000)
    minimum_lost_manpower: int = Field(ge=1, le=1000000)


class CityCombatRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['city-combat-1']
    maximum_active_orders: int = Field(ge=1, le=100)
    loot_permille: int = Field(ge=0, le=100)


class InterceptionRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['interception-1']
    maximum_active_orders: int = Field(ge=1, le=100)
    maximum_patrol_seconds: int = Field(ge=0, le=86400)


class ReinforcementRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['reinforcement-1']
    maximum_active_grants: int = Field(ge=1, le=100)
    maximum_active_orders: int = Field(default=16, ge=1, le=100)
    maximum_station_seconds: int = Field(default=86400, ge=0, le=86400)
class EscortRules(BaseModel):
    maximum_rendezvous_steps: int = Field(default=16, ge=1, le=64)
    maximum_wait_seconds: int = Field(default=3600, ge=0, le=86400)
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['escort-1']
    maximum_active_grants: int = Field(ge=1, le=100)
    maximum_active_orders: int = Field(default=16, ge=1, le=100)
