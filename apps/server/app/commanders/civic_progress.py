"""Owned civilian rewards; exact action timestamps, no writes during projection."""
from uuid import UUID, uuid5

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.commanders import engine, persistence
from app.commanders.models import Commander, CommanderReward
from app.content import Catalog
from app.economy.engine import State
from app.economy.timeline import WorkOrder
from app.worlds.models import World


def assigned(db: Session, world: World, city: City, role: str) -> Commander | None:
    return db.scalar(select(Commander).where(Commander.world_id == world.id,
        Commander.city_id == city.id, Commander.account_id == city.account_id,
        Commander.catalog_id == world.catalog_id, Commander.role == role))


def research(db: Session, world: World, city: City, catalog: Catalog, state: State,
             orders: list[WorkOrder], *, persist: bool) -> dict[UUID, engine.Commander]:
    """One research queue can complete at most one study per settlement call.

    Its XP is timestamped at completion. There is no subsequent running study
    inside that batch: a new study requires a later settled command. Thus updating
    the research-only bonus here changes no past work or production/post flows.
    Keep this guard until multiple simultaneous/queued research is implemented
    with intra-timeline reward boundaries. Industry bonuses are never touched.
    """
    rules = catalog.commanders
    if rules is None or rules.civic_rewards is None:
        return {}
    research_orders = [o for o in orders if o.kind == 'research']
    if len(research_orders) > 1:
        raise RuntimeError('Civic rewards require one research queue per city')
    completed = next((o for o in research_orders if o.completed_us is not None), None)
    if completed is None:
        return {}
    row = assigned(db, world, city, 'research')
    if row is None:
        return {}
    instant = completed.completed_us
    assert instant is not None
    officer = persistence.load(row, rules)
    if instant < row.recruited_us or not engine.ready(officer, instant):
        return {}
    event_id = uuid5(world.id, 'civic-research:' + completed.identifier)
    if persist:
        persistence.award(db, row, rules, event_id=event_id, source='civic:research',
                          base_xp=rules.civic_rewards.research_xp, game_us=instant)
        officer = persistence.load(row, rules)
    elif db.get(CommanderReward, (world.id, row.id, event_id)) is None:
        start = instant // (24 * engine.HOUR_US) * (24 * engine.HOUR_US)
        repetitions = db.scalar(select(func.count()).select_from(CommanderReward).where(
            CommanderReward.world_id == world.id, CommanderReward.commander_id == row.id,
            CommanderReward.source == 'civic:research', CommanderReward.game_us >= start,
            CommanderReward.game_us <= instant)) or 0
        engine.reward(officer, rules, rules.civic_rewards.research_xp, repetitions)
    state.commander_research_permille = engine.civic_effects(officer, rules, state.time_us)['research_speed_permille']
    return {row.id: officer}


def crafting(db: Session, world: World, city: City, catalog: Catalog,
             operation_id: UUID, game_us: int) -> int:
    rules = catalog.commanders
    if rules is None or rules.civic_rewards is None:
        return 0
    row = assigned(db, world, city, 'industry')
    if row is None or not engine.ready(persistence.load(row, rules), game_us):
        return 0
    return persistence.award(db, row, rules,
        event_id=uuid5(world.id, 'civic-crafting:' + str(operation_id)), source='civic:crafting',
        base_xp=rules.civic_rewards.crafting_xp, game_us=game_us)
