from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.commanders.rules import CommanderRules, Role, Slot
from app.worlds.schemas import ClockView, Command
from app.exploration.travel import TravelModifiers


class AcquireCommander(Command):
    candidate_id: UUID


class CraftEquipment(Command):
    item: str = Field(min_length=1, max_length=40)


class ChangeCommander(Command):
    commander_id: UUID
    action: Literal["assign", "learn", "equip", "unequip"]
    role: Role | None = None
    target_id: UUID | None = None
    skill: str | None = Field(default=None, min_length=1, max_length=40)
    item: str | None = Field(default=None, min_length=1, max_length=40)
    slot: Slot | None = None

    @model_validator(mode="after")
    def appropriate_fields(self) -> "ChangeCommander":
        if self.action == "assign":
            if ((self.role is None) != (self.target_id is None)
                    or any(v is not None for v in (self.skill, self.item, self.slot))):
                raise ValueError("Assignment requires matching role/target only")
        elif (self.role is not None or self.target_id is not None
              or (self.action == "learn") != (self.skill is not None)
              or (self.action == "equip") != (self.item is not None)
              or (self.action == "unequip") != (self.slot is not None)):
            raise ValueError("Invalid commander action fields")
        return self


class CandidateView(BaseModel):
    id: UUID
    call_sign: str
    rarity: str
    attributes: dict[str, int]
    credits_milli: int
    recruited: bool


class SpecialCandidateView(CandidateView):
    unlocked: bool


class CommanderView(BaseModel):
    id: UUID
    call_sign: str
    rarity: str
    level: int
    experience: int
    skill_points: int
    attributes: dict[str, int]
    skills: dict[str, int]
    equipment: dict[str, str]
    role: Role | None
    target_id: UUID | None
    condition: str
    unavailable_until_us: int
    editable: bool
    army_attack_permille: int
    travel_modifiers: TravelModifiers
    civic_effects: dict[str, int]


class CommandersView(BaseModel):
    city_id: UUID
    clock: ClockView
    simulated_us: int
    catching_up: bool
    rotation_ends_us: int
    rules: CommanderRules
    candidates: list[CandidateView]
    commanders: list[CommanderView]
    inventory: dict[str, int]
    balances: dict[str, int]
    crafting_available: bool
    researched: list[str]
    special_candidates: list[SpecialCandidateView] = Field(default_factory=list)
    returned_expedition_kinds: list[str] = Field(default_factory=list)
