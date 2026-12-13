"""Addressed map snapshots. Never write into a recipient's exploration history."""
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.cities.service import notify, world_clock
from app.diplomacy.alliance_models import Alliance, AllianceMember, SharedObservation
from app.exploration.models import Observation
from app.exploration.schemas import TileIntel
from app.military.service import prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view


class ObservationAddress(Command):
    alliance_id: UUID
    expected_alliance_revision: int = Field(strict=True, ge=1)
    recipient_id: UUID
    expected_report_revision: int = Field(strict=True, ge=0)


class ShareObservation(ObservationAddress):
    x: int = Field(strict=True, ge=0, le=255)
    y: int = Field(strict=True, ge=0, le=255)


class ReportView(BaseModel):
    sender_id: UUID
    recipient_id: UUID
    revision: int
    observed_us: int
    shared_us: int
    x: int
    y: int
    terrain: str
    resource: str | None
    city_name: str | None
    camp_kind: str | None
    outpost_name: str | None


def reports(db: Session, alliance: Alliance, city_id: UUID, capacity: int) -> list[ReportView]:
    rows = db.scalars(select(SharedObservation).where(SharedObservation.world_id == alliance.world_id,
        SharedObservation.alliance_id == alliance.id, or_(SharedObservation.sender_id == city_id,
        SharedObservation.recipient_id == city_id)).order_by(SharedObservation.revision.desc()).limit(2*(capacity-1)))
    return [ReportView.model_validate(row, from_attributes=True) for row in rows]


def update(db: Session, world: World, actor: UUID, body: ObservationAddress) -> CommandResult:
    city, catalog, now = prepare(db, world, actor, body)
    if catalog.alliance is None:
        raise HTTPException(409, 'alliances_not_active')
    if city.id == body.recipient_id:
        raise HTTPException(422, 'invalid_report_recipient')
    for cid in (city.id, body.recipient_id):
        member = db.get(AllianceMember, (world.id, cid))
        if not member or member.alliance_id != body.alliance_id:
            raise HTTPException(404, 'alliance_not_found')
    alliance = db.get_one(Alliance, (world.id, body.alliance_id))
    current = db.get(SharedObservation, (world.id, city.id, body.recipient_id))
    if (alliance.revision != body.expected_alliance_revision or
            (current.revision if current else 0) != body.expected_report_revision):
        raise HTTPException(409, 'alliance_report_changed')
    clock = world_clock(db, world)
    at = game_time(clock, now)
    if isinstance(body, ShareObservation):
        source = db.get(Observation, (world.id, actor, body.x, body.y))
        if source is None or source.observed_us > at:
            raise HTTPException(404, 'observation_unavailable')
        intel = TileIntel.model_validate(source.payload)
        row = current or SharedObservation(world_id=world.id, alliance_id=alliance.id, sender_id=city.id,
            recipient_id=body.recipient_id, account_id=actor)
        row.x, row.y, row.observed_us, row.shared_us = body.x, body.y, source.observed_us, at
        row.terrain, row.resource = intel.terrain, intel.resource
        row.city_name = intel.city.name if intel.city else None
        row.camp_kind = intel.camp.kind if intel.camp else None
        row.outpost_name = intel.outpost.name if intel.outpost else None
    elif current is None:
        raise HTTPException(409, 'alliance_report_changed')
    clock.revision += 1
    db.flush()
    if isinstance(body, ShareObservation):
        row.revision = clock.revision
        db.add(row)
    else:
        assert current is not None
        db.delete(current)
    db.flush()
    notify(db, city, clock, 'alliance_intel_changed', alliance.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
        result={'report_revision': clock.revision if isinstance(body, ShareObservation) else 0})
