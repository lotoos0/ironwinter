"""Owner-scoped raid intelligence; never join a hidden camp's current state."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.content import Catalog, canonical
from app.exploration.schemas import Position
from app.npc.raids import Raid
from app.npc.rules import RaidRules
from app.npc.service import stacks_adapter
from app.worlds.models import World


class RaidView(BaseModel):
    id: UUID
    phase: Literal["watching","warning","outbound","returning","completed"]
    changed_us: int
    due_us: int
    origin: Position | None
    camp_id: UUID | None
    units: dict[str,int]
    battle_id: UUID | None
    outcome: str
    resources_lost_milli: dict[str,int]


class RaidHistory(BaseModel):
    rules: RaidRules | None
    raids: list[RaidView]


def history(db: Session,world: World,account_id: UUID,catalog: Catalog,offset: int,limit: int) -> RaidHistory:
    rows = db.scalars(select(Raid).where(Raid.world_id==world.id,Raid.account_id==account_id)
        .order_by((Raid.phase=="completed"),Raid.sequence.desc(),Raid.id).offset(offset).limit(limit))
    return RaidHistory(rules=catalog.npc.raids if catalog.npc else None,raids=[RaidView(id=r.id,phase=r.phase,
        changed_us=r.changed_us,due_us=r.due_us,origin=Position(x=r.origin["x"],y=r.origin["y"]) if r.origin else None,
        camp_id=r.camp_id,units={s.unit:s.count for s in stacks_adapter.validate_json(canonical(r.units),strict=True)},
        battle_id=r.battle_id,outcome=r.outcome,resources_lost_milli=r.loot) for r in rows])
