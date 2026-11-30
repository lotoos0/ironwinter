"""City roles are derived at the settled checkpoint, never from a client balance."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.commanders import engine, persistence
from app.commanders.models import Commander
from app.content import Catalog
from app.economy.engine import State
from app.worlds.models import World


def attach(db: Session, world: World, city: City, catalog: Catalog, state: State) -> None:
    state.commander_industry_permille = state.commander_research_permille = 0
    if catalog.commanders is None:
        return
    for row in db.scalars(select(Commander).where(Commander.world_id == world.id,
        Commander.city_id == city.id, Commander.account_id == city.account_id,
        Commander.catalog_id == world.catalog_id, Commander.role.in_(["industry", "research"]))):
        values = engine.civic_effects(persistence.load(row, catalog.commanders), catalog.commanders, state.time_us)
        state.commander_industry_permille += values["industrial_output_permille"]
        state.commander_research_permille += values["research_speed_permille"]
