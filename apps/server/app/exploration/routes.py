from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.exploration.schemas import MapView
from app.exploration.service import map_view
from app.models import LoginSession
from app.security import DB, current_session, rate_limit
from app.worlds.service import member, visible_world, world_catalog

router = APIRouter(prefix="/api/v1/worlds", tags=["exploration"])
Reader = Annotated[LoginSession, Depends(current_session)]


@router.get("/{world_id}/map", response_model=MapView)
def chunk(world_id: UUID, db: DB, actor: Reader,
          x: Annotated[int | None, Query(ge=0, le=255)] = None,
          y: Annotated[int | None, Query(ge=0, le=255)] = None,
          width: Annotated[int, Query(ge=1, le=32)] = 16,
          height: Annotated[int, Query(ge=1, le=32)] = 16) -> MapView:
    world = visible_world(db, world_id, actor.account_id, lock=False)
    member(db, world.id, actor.account_id)
    rules = world_catalog(db, world).exploration
    if rules is None:
        raise HTTPException(409, "exploration_not_active")
    rate_limit(str(actor.account_id), limit=120, namespace="map-read")
    return map_view(db, world, actor.account_id, rules, x, y, width, height)
