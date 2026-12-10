"""Bounded exact-time provider economies before actual city-defense events.

This drains checkpoints only. It never advances a physical mission, decides
legal combat admission, invents casualties or records an unimplemented battle.
"""
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.content import Catalog
from app.diplomacy.reinforcement_models import ReinforcementOrder, ReinforcementStation
from app.economy.kernel import settle_economy_timeline
from app.economy.models import EconomyCheckpoint
from app.exploration.missions import Mission
from app.worlds.models import World


def occupants(world: World, recipient: City, at: int) -> Select[tuple[UUID]]:
    # Native arrived windows, actual held position and the original owned
    # mission define occupancy; accepted future routes are never participants.
    return select(ReinforcementOrder.mission_id).join(ReinforcementStation,
        (ReinforcementStation.world_id == ReinforcementOrder.world_id) &
        (ReinforcementStation.mission_id == ReinforcementOrder.mission_id)).join(Mission,
        (Mission.world_id == ReinforcementOrder.world_id) &
        (Mission.id == ReinforcementOrder.mission_id)).where(
        ReinforcementOrder.world_id == world.id, ReinforcementOrder.catalog_id == world.catalog_id,
        ReinforcementOrder.recipient_city_id == recipient.id,
        ReinforcementOrder.recipient_account_id == recipient.account_id,
        ReinforcementStation.arrived_us <= at, ReinforcementStation.expires_us > at,
        ReinforcementStation.closed_us.is_(None), Mission.catalog_id == world.catalog_id,
        Mission.kind == 'reinforce', Mission.status == 'outbound', Mission.return_plan == {},
        Mission.recall_requested_us.is_(None), Mission.step == Mission.plan['turn_index'].as_integer())


def providers(db: Session, world: World, recipient: City, at: int) -> Select[tuple[City]]:
    present = select(ReinforcementOrder.city_id).where(ReinforcementOrder.world_id == world.id,
        ReinforcementOrder.mission_id.in_(occupants(world, recipient, at)))
    return select(City).join(EconomyCheckpoint,
        (EconomyCheckpoint.world_id == City.world_id) & (EconomyCheckpoint.city_id == City.id)).where(
        City.world_id == world.id, City.id != recipient.id, City.id.in_(present),
        EconomyCheckpoint.catalog_id == world.catalog_id, EconomyCheckpoint.settled_us != at).order_by(City.id)


def settle_providers(db: Session, world: World, catalog: Catalog, recipient: City, at: int,
                     *, max_segments: int = 128, city_limit: int = 64) -> bool:
    """Return pending under one shared segment budget and bounded city page.

    Callers hold the world transaction and must not resolve the battle until
    False. Checkpoints at the exact boundary disappear from subsequent pages,
    so partial progress resumes without rescanning all world memberships or
    repeatedly spending the budget on already settled providers.
    """
    if (type(at) is not int or at < 0 or type(max_segments) is not int or max_segments < 0
            or type(city_limit) is not int or not 1 <= city_limit <= 64):
        raise ValueError('Invalid reinforcement economy budget/time')
    if recipient.world_id != world.id:
        raise RuntimeError('Cross-world reinforcement defense economy')
    if catalog.reinforcement is None:
        return False
    query = providers(db, world, recipient, at)
    remaining = max_segments
    for city in db.scalars(query.limit(city_limit)):
        checkpoint = db.get(EconomyCheckpoint, (world.id, city.id))
        assert checkpoint is not None
        if checkpoint.settled_us > at:
            raise RuntimeError('Reinforcement provider crossed its defense economy boundary')
        if not remaining:
            return True
        state, trace = settle_economy_timeline(db, world, city, catalog, at, max_segments=remaining)
        remaining -= max(1, trace.economy.segments)
        if state.time_us < at:
            return True
    return db.scalar(query.limit(1)) is not None
