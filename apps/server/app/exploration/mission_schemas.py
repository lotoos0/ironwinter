from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.exploration.schemas import Position
from app.exploration.travel import TravelModifiers
from app.worlds.schemas import Command
from app.commanders.loot import EquipmentCargo


class DispatchScout(Command):
    army_id: UUID
    x: int = Field(strict=True, ge=0, le=255)
    y: int = Field(strict=True, ge=0, le=255)


class DispatchExpedition(Command):
    army_id: UUID
    camp_id: UUID
    confirm_losses: Literal[True]


class DispatchBossClaim(Command):
    army_id: UUID
    reward_id: UUID


class MissionQuote(BaseModel):
    army_id: UUID
    target: Position
    duration_us: int
    outward_us: int
    cost: dict[str, int]
    cargo_milli: int
    vision: int
    speed: int
    modifiers: TravelModifiers = Field(default_factory=TravelModifiers)


class FieldSupplyView(BaseModel):
    recipient_phase: Literal['moving', 'patrol', 'reinforcement'] = 'moving'
    reinforcement_expires_us: int | None = None
    patrol_expires_us: int | None = None
    recipient_id: UUID
    recipient_step: int
    target: Position
    meeting_us: int
    goods_milli: dict[str, int]
    accepted_milli: dict[str, int]
    outcome: str
    settled_us: int | None


class ReinforcementView(BaseModel):
    phase: Literal['approach', 'station', 'returning', 'completed']
    arrived_us: int | None
    expires_us: int | None
    closed_us: int | None
    outcome: Literal['expired', 'blocked', 'recalled', 'lost', 'dismissed', 'retreated'] | None


class MissionView(BaseModel):
    escort_phase: Literal['approach', 'following', 'returning', 'completed'] | None = None
    reinforcement: ReinforcementView | None = None
    patrolling: bool = False
    id: UUID
    army_id: UUID
    army_name: str
    kind: Literal["scout","expedition","boss_claim","outpost_found","outpost_supply","outpost_collect","outpost_upgrade","market_delivery","field_supply","city_attack","intercept","reinforce","escort"]
    status: Literal["outbound", "returning", "completed"]
    target: Position
    position: Position
    started_us: int
    next_due_us: int
    return_us: int | None
    observed_us: int
    step: int
    total_steps: int
    catching_up: bool
    supplies_milli: dict[str, int]
    reserved_milli: dict[str, int]
    returned_milli: dict[str, int]
    battle_id: UUID | None = None
    outcome: str = ""
    carried_loot_milli: dict[str,int] = Field(default_factory=dict)
    delivered_loot_milli: dict[str,int] = Field(default_factory=dict)
    abandoned_milli: dict[str,int] = Field(default_factory=dict)
    supply_shortage: bool = False
    recall_requested_us: int | None = None
    recalled_us: int | None = None
    outpost_id: UUID | None = None
    personnel: int = 0
    lost_personnel: int = 0
    cargo_reason: str = "expedition_loot"
    modifiers: TravelModifiers = Field(default_factory=TravelModifiers)
    equipment_cargo: EquipmentCargo = Field(default_factory=EquipmentCargo)
    rail_blocked: bool = False
    rail_wait_since_us: int | None = None
    field_supply: FieldSupplyView | None = None
