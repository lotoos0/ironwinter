"""Private bounded consent facts; permission is revalidated by actual actions."""
from typing import Literal
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.diplomacy.reinforcement_models import ReinforcementPermit, ReinforcementOrder, ReinforcementStation, ReinforcementDismissal
from app.cities.service import world_clock
from app.exploration.missions import Mission
from app.simulation.clock import game_time
from app.military.service import city_catalog
from app.worlds.models import World


class PermissionView(BaseModel):
    id: UUID
    other_city_id: UUID
    other_city_name: str
    allowed: bool
    issued_us: int
    revision: int


class DeploymentView(BaseModel):
    mission_id: UUID
    other_city_id: UUID
    other_city_name: str
    issued_us: int
    station_seconds: int
    phase: Literal['approach', 'station', 'returning', 'completed']
    arrived_us: int | None
    expires_us: int | None
    closed_us: int | None
    outcome: str | None
    dismissal_requested_us: int | None
    dismissible: bool


def permissions(db: Session, world: World, actor: UUID, direction: Literal['incoming', 'outgoing'],
                offset: int, limit: int) -> list[PermissionView]:
    city, catalog = city_catalog(db, world, actor)
    if catalog.reinforcement is None:
        raise HTTPException(409, 'reinforcement_not_active')
    if direction not in {'incoming', 'outgoing'} or not 0 <= offset <= 100000 or not 1 <= limit <= 50:
        raise ValueError('Invalid reinforcement permission page')
    incoming = direction == 'incoming'
    owned = ReinforcementPermit.provider_city_id if incoming else ReinforcementPermit.recipient_city_id
    account = ReinforcementPermit.provider_account_id if incoming else ReinforcementPermit.recipient_account_id
    other = ReinforcementPermit.recipient_city_id if incoming else ReinforcementPermit.provider_city_id
    latest = select(ReinforcementPermit.id).where(ReinforcementPermit.world_id == world.id,
        owned == city.id, account == actor).distinct(other).order_by(other, ReinforcementPermit.revision.desc())
    rows = db.execute(select(ReinforcementPermit, City.name).join(City, City.id == other).where(
        ReinforcementPermit.world_id == world.id, owned == city.id, account == actor,
        ReinforcementPermit.id.in_(latest)).order_by(ReinforcementPermit.issued_us.desc(),
            ReinforcementPermit.id).offset(offset).limit(limit))
    return [PermissionView(id=row.id, other_city_id=row.recipient_city_id if incoming else row.provider_city_id,
        other_city_name=name, allowed=row.allowed, issued_us=row.issued_us, revision=row.revision) for row, name in rows]


def deployments(db: Session, world: World, actor: UUID, direction: Literal['incoming', 'outgoing'],
                offset: int, limit: int) -> list[DeploymentView]:
    city, catalog = city_catalog(db, world, actor)
    if catalog.reinforcement is None:
        raise HTTPException(409, 'reinforcement_not_active')
    if direction not in {'incoming', 'outgoing'} or not 0 <= offset <= 100000 or not 1 <= limit <= 50:
        raise ValueError('Invalid reinforcement deployment page')
    incoming = direction == 'incoming'
    owned = ReinforcementOrder.recipient_city_id if incoming else ReinforcementOrder.city_id
    account = ReinforcementOrder.recipient_account_id if incoming else ReinforcementOrder.account_id
    other = ReinforcementOrder.city_id if incoming else ReinforcementOrder.recipient_city_id
    now = game_time(world_clock(db, world), datetime.now(UTC))
    rows = db.execute(select(ReinforcementOrder, ReinforcementStation, Mission.status,
        Mission.return_plan == {}, Mission.recall_requested_us.is_(None), ReinforcementDismissal, City.name)
        .join(ReinforcementStation, (ReinforcementStation.world_id == ReinforcementOrder.world_id) &
            (ReinforcementStation.mission_id == ReinforcementOrder.mission_id))
        .join(Mission, (Mission.world_id == ReinforcementOrder.world_id) & (Mission.id == ReinforcementOrder.mission_id))
        .outerjoin(ReinforcementDismissal, (ReinforcementDismissal.world_id == ReinforcementOrder.world_id) &
            (ReinforcementDismissal.mission_id == ReinforcementOrder.mission_id)).join(City, City.id == other).where(
            ReinforcementOrder.world_id == world.id, owned == city.id, account == actor)
        .order_by(ReinforcementOrder.issued_us.desc(), ReinforcementOrder.mission_id).offset(offset).limit(limit))
    result = []
    for order, station, status, original_route, not_recalled, dismissal, name in rows:
        result.append(DeploymentView.model_validate({'mission_id': order.mission_id,
            'other_city_id': order.city_id if incoming else order.recipient_city_id, 'other_city_name': name,
            'issued_us': order.issued_us, 'station_seconds': order.station_seconds,
            'phase': 'completed' if status == 'completed' else 'returning' if status == 'returning'
                else 'station' if station.arrived_us is not None and station.closed_us is None else 'approach',
            'arrived_us': station.arrived_us, 'expires_us': station.expires_us, 'closed_us': station.closed_us,
            'outcome': station.outcome, 'dismissal_requested_us': dismissal.issued_us if dismissal else None,
            'dismissible': incoming and dismissal is None and status == 'outbound' and original_route
                and not_recalled and station.closed_us is None
                and (station.expires_us is None or now < station.expires_us)}))
    return result
