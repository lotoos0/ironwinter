"""Validated early release and fixed-price ransom under the world transaction."""
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, world_clock, own_city
from app.commanders import persistence
from app.commanders.custody_models import CaptureResolution, CommanderCapture
from app.commanders.models import Commander
from app.economy.engine import INVENTORY_DENOMINATOR as Q, Trace, change_stock
from app.economy.kernel import replan_city, settle_economy_timeline
from app.economy.persistence import load_state, save_state
from app.military.service import prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, member, world_catalog


class ResolveCapture(Command):
    capture_id: UUID
    action: Literal['ransom', 'release']
    confirm: Literal[True]
    expected_revision: int | None = Field(default=None, strict=True, ge=0)

    @field_validator('confirm', mode='before')
    @classmethod
    def explicit_confirmation(cls, value: object) -> bool:
        if value is not True:
            raise ValueError('Explicit custody action confirmation is required')
        return True


class CaptureView(BaseModel):
    capture_id: UUID
    commander_id: UUID | None
    call_sign: str
    other_city_id: UUID
    other_city_name: str
    captured_us: int
    release_due_us: int
    remaining_real_us: int
    ransom_quantity: int
    status: Literal['held', 'ransom', 'released', 'expired']
    resolved_us: int | None
    paid_quantity: int


def listing(db: Session, world: World, actor: UUID, direction: Literal['owned', 'held'],
            offset: int, limit: int) -> list[CaptureView]:
    member(db, world.id, actor)
    city, catalog = own_city(db, world.id, actor), world_catalog(db, world)
    if catalog.commander_capture is None:
        raise HTTPException(409, 'commander_capture_not_active')
    if direction not in {'owned', 'held'} or not 0 <= offset <= 100000 or not 1 <= limit <= 50:
        raise ValueError('Invalid custody page')
    clock = world_clock(db, world)
    at = game_time(clock, datetime.now(UTC))
    owned = direction == 'owned'
    rows = db.execute(select(CommanderCapture, Commander.call_sign, City.id, City.name, CaptureResolution)
        .join(Commander, (Commander.world_id == CommanderCapture.world_id) & (Commander.id == CommanderCapture.commander_id))
        .join(City, City.id == (CommanderCapture.captor_city_id if owned else CommanderCapture.city_id))
        .outerjoin(CaptureResolution, (CaptureResolution.world_id == CommanderCapture.world_id)
            & (CaptureResolution.capture_id == CommanderCapture.id))
        .where(CommanderCapture.world_id == world.id,
            (CommanderCapture.city_id if owned else CommanderCapture.captor_city_id) == city.id)
        .order_by(CommanderCapture.captured_us.desc(), CommanderCapture.id).offset(offset).limit(limit))
    result = []
    for capture, call_sign, other_id, other_name, resolution in rows:
        status: Literal['held', 'ransom', 'released', 'expired'] = 'held'
        if resolution is not None:
            if resolution.reason == 'ransom':
                status = 'ransom'
            elif resolution.reason == 'released':
                status = 'released'
            else:
                raise RuntimeError('Unknown immutable capture resolution')
        elif at >= capture.release_due_us:
            status = 'expired'
        result.append(CaptureView(capture_id=capture.id, commander_id=capture.commander_id if owned else None,
            call_sign=call_sign, other_city_id=other_id, other_city_name=other_name,
            captured_us=capture.captured_us, release_due_us=capture.release_due_us,
            remaining_real_us=max(0, (capture.release_due_us-at+clock.speed-1)//clock.speed) if status == 'held' else 0,
            ransom_quantity=capture.ransom_quantity, status=status,
            resolved_us=resolution.resolved_us if resolution else capture.release_due_us if status == 'expired' else None,
            paid_quantity=resolution.paid_quantity if resolution else 0))
    return result


def resolve(db: Session, world: World, actor: UUID, key: UUID, body: ResolveCapture) -> CommandResult:
    city, catalog, now = prepare(db, world, actor, body)
    if catalog.commander_capture is None:
        raise HTTPException(409, 'commander_capture_not_active')
    capture = db.get(CommanderCapture, (world.id, body.capture_id))
    if capture is None or city.id not in {capture.city_id, capture.captor_city_id}:
        raise HTTPException(404, 'capture_not_found')
    owner_action = body.action == 'ransom'
    expected_party = (capture.city_id, capture.account_id) if owner_action else (capture.captor_city_id, capture.captor_account_id)
    if (city.id, actor) != expected_party:
        raise HTTPException(403, 'capture_action_forbidden')
    clock = world_clock(db, world)
    at = game_time(clock, now)
    if (at >= capture.release_due_us or at < capture.captured_us
            or db.get(CaptureResolution, (world.id, capture.id)) is not None):
        raise HTTPException(409, 'capture_not_active')
    owner = db.get(City, capture.city_id)
    captor = db.get(City, capture.captor_city_id)
    assert owner is not None and captor is not None and catalog.commanders is not None
    row = persistence.own(db, world, owner, capture.commander_id)
    if (row.condition != 'captured' or row.unavailable_until_us != capture.release_due_us
            or row.role is not None or row.army_id is not None):
        raise HTTPException(409, 'capture_not_active')
    paid = capture.ransom_quantity if owner_action else 0
    if paid:
        receiver, _ = settle_economy_timeline(db, world, captor, catalog, at)
        if receiver.time_us != at:
            raise HTTPException(409, 'catchup_pending')
        payer = load_state(db, world, owner, catalog)
        assert payer.time_us == at and receiver.plan is not None
        if payer.stocks['credits'] < paid*Q:
            raise HTTPException(409, 'insufficient_resources')
        if receiver.plan.capacities['credits']-receiver.total('credits') < paid*Q:
            raise HTTPException(409, 'ransom_capacity')
        outgoing, incoming = Trace(), Trace()
        transfer_id = uuid5(capture.id, str(actor)+':'+str(key))
        change_stock(payer, 'credits', -paid*Q, 'commander_ransom_paid', outgoing)
        change_stock(receiver, 'credits', paid*Q, 'commander_ransom_received', incoming)
        save_state(db, world, owner, catalog, payer, outgoing, transfer_id)
        save_state(db, world, captor, catalog, receiver, incoming, transfer_id)
    state = persistence.load(row, catalog.commanders)
    state.condition, state.unavailable_until_us = 'ready', 0
    persistence.save(row, state, catalog.commanders)
    replan_city(db, world, owner, catalog)
    if paid:
        replan_city(db, world, captor, catalog)
    clock.revision += 1
    resolution = CaptureResolution(world_id=world.id, capture_id=capture.id,
        city_id=capture.city_id, account_id=capture.account_id,
        captor_city_id=capture.captor_city_id, captor_account_id=capture.captor_account_id,
        captured_us=capture.captured_us, release_due_us=capture.release_due_us,
        ransom_quantity=capture.ransom_quantity, actor_city_id=city.id, actor_account_id=actor,
        command_id=key, resolved_us=at, world_revision=clock.revision,
        reason='ransom' if owner_action else 'released', paid_quantity=paid)
    db.add(resolution)
    db.flush()
    notify(db, owner, clock, 'commander_released', row.id)
    notify(db, captor, clock, 'capture_resolved', capture.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={
        'capture_id': str(capture.id), 'commander_id': str(row.id) if owner_action else None,
        'reason': resolution.reason, 'paid_quantity': paid})
