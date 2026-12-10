"""Recipient may dismiss one accepted journey without commanding its army."""
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, world_clock
from app.diplomacy.reinforcement_models import ReinforcementDismissal, ReinforcementOrder, ReinforcementStation
from app.exploration.missions import Mission
from app.military.service import prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view


def dismiss(db: Session, world: World, actor: UUID, mission_id: UUID, body: Command) -> CommandResult:
    recipient, catalog, now = prepare(db, world, actor, body)
    if catalog.reinforcement is None:
        raise HTTPException(409, 'reinforcement_not_active')
    order = db.get(ReinforcementOrder, (world.id, mission_id))
    if order is None or (order.recipient_city_id, order.recipient_account_id) != (recipient.id, actor):
        raise HTTPException(404, 'reinforcement_not_found')
    clock = world_clock(db, world)
    at = game_time(clock, now)
    previous = db.get(ReinforcementDismissal, (world.id, mission_id))
    if previous is not None:
        return CommandResult(world_id=world.id, clock=clock_view(clock, now),
            result={'mission_id': str(mission_id), 'dismissed': True})
    mission = db.get(Mission, mission_id)
    station = db.get(ReinforcementStation, (world.id, mission_id))
    if (mission is None or station is None or mission.status != 'outbound' or mission.return_plan
            or mission.recall_requested_us is not None or station.closed_us is not None
            or (station.expires_us is not None and at >= station.expires_us)):
        raise HTTPException(409, 'reinforcement_not_dismissible')
    clock.revision += 1
    db.flush([clock])
    db.add(ReinforcementDismissal(world_id=world.id, mission_id=mission_id,
        recipient_city_id=recipient.id, recipient_account_id=actor, issued_us=at, revision=clock.revision))
    db.flush()
    # Wake only this stationary mission. Approaching troops must reach their next
    # actual tile; recipient commands never alter provider recall timestamps.
    if station.arrived_us is not None and mission.due_us > at:
        mission.due_us = at
    provider = db.get(City, order.city_id)
    assert provider is not None
    notify(db, recipient, clock, 'reinforcement_dismissed', mission_id)
    notify(db, provider, clock, 'reinforcement_dismissed', mission_id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
        result={'mission_id': str(mission_id), 'dismissed': True})
