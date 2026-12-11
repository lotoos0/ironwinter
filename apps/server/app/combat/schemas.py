from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.admin.service import AdminCommand
from app.combat.engine import Environment, Round, Side, Stack
from app.combat.coalition import CoalitionRound, FormationResult
from app.combat.rules import CombatProfile


class EnemyUnit(BaseModel):
    model_config = {"extra": "forbid"}
    unit: str = Field(min_length=1, max_length=40)
    count: int = Field(strict=True, ge=1, le=100000)


class SkirmishCommand(AdminCommand):
    army_id: UUID
    confirm_losses: Literal[True]
    enemy_units: list[EnemyUnit] = Field(min_length=1, max_length=8)
    terrain: Literal["frozen_plains", "iron_mountains", "dead_cities", "black_forest", "frozen_lakes", "thermal_valleys"]
    source_side: Literal["attacker", "defender"] = "attacker"
    include_city_defenses: bool = False
    seed: int | None = Field(default=None, strict=True, ge=0, lt=2**63)

    @model_validator(mode="after")
    def bounded_enemy(self) -> "SkirmishCommand":
        if (len({unit.unit for unit in self.enemy_units}) != len(self.enemy_units)
                or sum(unit.count for unit in self.enemy_units) > 100000
                or self.include_city_defenses and self.source_side != "defender"):
            raise ValueError("Invalid development opponent/defense selection")
        return self


class BattleSummary(BaseModel):
    id: UUID
    army_id: UUID
    army_name: str
    army_kind: str
    city_name: str
    game_us: int
    kind: str
    source_side: str
    winner: str
    reason: str
    rounds: int
    units_lost: int
    population_lost: int


class BuildingEffect(BaseModel):
    plot: int
    building: str
    before: int
    after: int
    residual_before: int
    residual_after: int
    damage_milli: int


class CommanderBattleEffect(BaseModel):
    id: UUID
    call_sign: str
    attack_permille: int
    attributes: dict[str, int]
    experience_gained: int
    level_before: int
    level_after: int
    condition: str
    unavailable_until_us: int


class BattleEffects(BaseModel):
    population_before: int
    population_after: int
    population_lost: int
    units_lost: dict[str, int]
    buildings: list[BuildingEffect]
    loot_collected_milli: dict[str,int] = Field(default_factory=dict)
    npc_kind: str | None = None
    npc_stage: int | None = None
    resources_lost_milli: dict[str, int] = Field(default_factory=dict)
    boss_reward_pending: bool = False
    commander: CommanderBattleEffect | None = None
    equipment_collected: dict[str, int] = Field(default_factory=dict)


class BattleDetail(BattleSummary):
    field_encounter: bool = False
    seed: str
    catalog_id: str
    military_content_hash: str
    environment: Environment
    attacker_initial: Side
    defender_initial: Side
    attacker_survivors: tuple[Stack, ...]
    defender_survivors: tuple[Stack, ...]
    attacker_recon: int
    defender_recon: int
    profiles: dict[str, CombatProfile]
    round_details: list[Round]
    effects: BattleEffects


class CoalitionEffects(BattleEffects):
    damage_dealt_milli: int


class CoalitionBattleDetail(BattleSummary):
    version: Literal[2] = 2
    seed: str
    catalog_id: str
    military_content_hash: str
    environment: Environment
    attackers: tuple[FormationResult, ...]
    defenders: tuple[FormationResult, ...]
    attacker_recon: int
    defender_recon: int
    profiles: dict[str, CombatProfile]
    formation_names: dict[str, str]
    formation_kinds: dict[str, Literal['garrison', 'field']] = Field(default_factory=dict)
    round_details: list[CoalitionRound]
    effects: CoalitionEffects


class ReplayView(BaseModel):
    battle_id: UUID
    matches: bool
    stored_hash: str
    replay_hash: str
