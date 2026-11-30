"""Deterministic physical item loot and capacity accounting; no database access."""
import hashlib
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.commanders.rules import CommanderRules, RARITIES


class EquipmentCargo(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    carried: dict[str, int] = Field(default_factory=dict, max_length=100)
    delivered: dict[str, int] = Field(default_factory=dict, max_length=100)
    abandoned: dict[str, int] = Field(default_factory=dict, max_length=100)
    source_id: UUID | None = None

    @model_validator(mode="after")
    def quantities(self) -> "EquipmentCargo":
        if any(not name or len(name) > 40 or type(count) is not int or not 1 <= count <= 10000
               for group in (self.carried, self.delivered, self.abandoned) for name, count in group.items()):
            raise ValueError("Invalid physical equipment counts")
        return self


def drops(rules: CommanderRules, seed: int, camp_id: UUID, generation: int,
          kind: str, stage: int) -> dict[str, int]:
    if (type(seed) is not int or seed < 0 or type(generation) is not int or generation < 0
            or type(stage) is not int or not 1 <= stage <= 10 or not isinstance(camp_id, UUID)):
        raise ValueError("Invalid expedition equipment source")
    result: dict[str, int] = {}
    for index, definition in enumerate(rules.expedition_loot.get(kind, [])):
        if stage < definition.minimum_stage:
            continue
        material = f"equipment-loot-1:{seed}:{camp_id}:{generation}:{index}".encode()
        rolled = int.from_bytes(hashlib.sha256(material).digest()[:8], "big") % 1000
        if rolled < definition.chance_permille:
            result[definition.item] = result.get(definition.item, 0) + definition.quantity
    return result


def bulk(rules: CommanderRules, items: dict[str, int]) -> int:
    EquipmentCargo(carried=items)
    if not set(items) <= set(rules.equipment):
        raise ValueError("Unknown carried equipment")
    return sum(count * rules.equipment[item].cargo_milli for item, count in items.items())


def fit(rules: CommanderRules, items: dict[str, int], room_milli: int) -> tuple[dict[str, int], dict[str, int]]:
    bulk(rules, items)
    if type(room_milli) is not int or room_milli < 0:
        raise ValueError("Invalid equipment cargo space")
    kept, lost = {}, {}
    for item in sorted(items, key=lambda name: (-RARITIES.index(rules.equipment[name].rarity), name)):
        count = min(items[item], room_milli // rules.equipment[item].cargo_milli)
        if count:
            kept[item] = count
            room_milli -= count * rules.equipment[item].cargo_milli
        if count < items[item]:
            lost[item] = items[item] - count
    return kept, lost
