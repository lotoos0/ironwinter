"""Private entitlement history, not a global boss intelligence endpoint."""
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.exploration.schemas import Position
from app.npc.boss_models import BossReward
from app.npc.models import Camp
from app.worlds.models import World


class BossRewardView(BaseModel):
    id: UUID
    camp_id: UUID
    generation: int
    position: Position
    created_us: int
    expires_us: int
    expired: bool
    original_milli: dict[str,int]
    remaining_milli: dict[str,int]


def history(db: Session, world: World, account_id: UUID, at: int, offset: int, limit: int) -> list[BossRewardView]:
    rows = db.execute(select(BossReward,Camp).join(Camp,(Camp.world_id==BossReward.world_id)&(Camp.id==BossReward.camp_id))
        .where(BossReward.world_id==world.id,BossReward.account_id==account_id)
        .order_by(BossReward.created_us.desc(),BossReward.id).offset(offset).limit(limit))
    return [BossRewardView(id=r.id,camp_id=r.camp_id,generation=r.generation,position=Position(x=c.x,y=c.y),
        created_us=r.created_us,expires_us=r.expires_us,expired=at>=r.expires_us,
        original_milli=r.original,remaining_milli=r.remaining) for r,c in rows]
