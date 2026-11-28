"""Owned synchronized research posts share the city transaction and timestamp."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.content import Catalog
from app.economy.engine import State
from app.economy.timeline import TimelineTrace, WorkOrder
from app.outposts.models import Outpost
from app.outposts.persistence import load, save
from app.research.support import advance_supported, current_bonus
from app.worlds.models import World


def owned(db: Session, world: World, city: City) -> list[Outpost]:
    return list(db.scalars(select(Outpost).where(Outpost.world_id == world.id,
        Outpost.city_id == city.id, Outpost.account_id == city.account_id,
        Outpost.kind == "research").order_by(Outpost.id)))


def attach(db: Session, world: World, city: City, catalog: Catalog, state: State) -> None:
    remotes = [load(world, catalog, row) for row in owned(db, world, city)]
    state.research_support_permille = current_bonus(state, remotes, catalog)


def advance_city(db: Session, world: World, city: City, catalog: Catalog, state: State,
                 orders: list[WorkOrder], target_us: int, *, max_segments: int,
                 persist: bool) -> TimelineTrace:
    rows = owned(db, world, city)
    remotes = [load(world, catalog, row) for row in rows]
    result = advance_supported(state, catalog, orders, remotes, target_us, max_segments=max_segments)
    if persist:
        for row, remote in zip(rows, remotes, strict=True):
            save(db, row, remote, reason="operations", correlation_id=row.id)
    return result
