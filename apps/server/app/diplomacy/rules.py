"""Versioned multiplayer protection rules, inactive without an explicit snapshot."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ProtectionRules(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)
    algorithm: Literal['protection-1']
    beginner_real_hours: int = Field(ge=1, le=720)
    recovery_real_hours: int = Field(ge=1, le=720)
