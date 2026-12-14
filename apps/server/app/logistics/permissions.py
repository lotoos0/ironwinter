"""Explicit, scoped rail consent. Revocation affects new use, never erases paid work."""
from datetime import datetime
from typing import Literal, cast
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, StrictBool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City, Plot
from app.cities.service import notify, own_city, world_clock
from app.content import Catalog
from app.diplomacy.alliance_models import AllianceRailGrant
from app.economy.persistence import load_state
from app.logistics.models import RailPermit, RailTrack
from app.military.service import prepare
from app.simulation.clock import game_time
from app.worlds.models import World, WorldClock
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, member, world_catalog

Scope = Literal['network', 'endpoint']
Direction = Literal['incoming', 'outgoing']


class SetRailPermission(Command):
    beneficiary_city_id: UUID
    scope: Scope
    allowed: StrictBool


class RailPermissionView(BaseModel):
    id: UUID
    owner_city_id: UUID
    beneficiary_city_id: UUID
    scope: Scope
    allowed: bool
    issued_us: int
    revision: int


def current(db: Session, world: World, *, owner: UUID | None = None,
            beneficiary: UUID | None = None) -> list[RailPermit]:
    query = select(RailPermit).where(RailPermit.world_id == world.id)
    if owner is not None:
        query = query.where(RailPermit.owner_city_id == owner)
    if beneficiary is not None:
        query = query.where(RailPermit.beneficiary_city_id == beneficiary)
    return list(db.scalars(query.distinct(RailPermit.owner_city_id, RailPermit.beneficiary_city_id, RailPermit.scope)
        .order_by(RailPermit.owner_city_id, RailPermit.beneficiary_city_id, RailPermit.scope, RailPermit.revision.desc())))


def allowed(db: Session, world: World, owner: UUID, beneficiary: UUID, scope: Scope) -> bool:
    if scope not in {'network', 'endpoint'}:
        raise ValueError('Invalid rail permission scope')
    if owner == beneficiary:
        city = db.get(City, owner)
        return city is not None and city.world_id == world.id
    row = db.scalar(select(RailPermit).where(RailPermit.world_id == world.id,
        RailPermit.owner_city_id == owner, RailPermit.beneficiary_city_id == beneficiary,
        RailPermit.scope == scope).order_by(RailPermit.revision.desc()).limit(1))
    return row is not None and row.allowed


def network(db: Session, world: World, city: City, catalog: Catalog) -> list[RailTrack]:
    if city.world_id != world.id or catalog.rail is None:
        raise ValueError('Rail network requires an owned city in an active rail world')
    owners = {city.id, *(p.owner_city_id for p in current(db, world, beneficiary=city.id)
                        if p.scope == 'network' and p.allowed)}
    return list(db.scalars(select(RailTrack).where(RailTrack.world_id == world.id,
        RailTrack.catalog_id == world.catalog_id, RailTrack.city_id.in_(owners),
        RailTrack.commissioned_us.is_not(None), RailTrack.condition >= catalog.rail.minimum_condition)
        .order_by(RailTrack.a_x, RailTrack.a_y, RailTrack.b_x, RailTrack.b_y)))


def result(world: World, clock: WorldClock, now: datetime, body: SetRailPermission, identifier: UUID | None) -> CommandResult:
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={
        'permission_id': str(identifier) if identifier else None, 'beneficiary_city_id': str(body.beneficiary_city_id),
        'scope': body.scope, 'allowed': body.allowed})


def set_permission(db: Session, world: World, account_id: UUID, key: UUID,
                   body: SetRailPermission) -> CommandResult:
    owner, catalog, now = prepare(db, world, account_id, body)
    return apply_permission(db, world, owner, catalog, now, key, body)


def apply_permission(db: Session, world: World, owner: City, catalog: Catalog, now: datetime,
                     key: UUID, body: SetRailPermission) -> CommandResult:
    account_id = owner.account_id
    if catalog.rail is None:
        raise HTTPException(409, 'rail_not_active')
    beneficiary = db.get(City, body.beneficiary_city_id)
    if beneficiary is None or beneficiary.world_id != world.id:
        raise HTTPException(404, 'rail_city_not_found')
    if beneficiary.id == owner.id:
        raise HTTPException(409, 'rail_permission_self')
    clock = world_clock(db, world)
    at_us = game_time(clock, now)
    permissions = current(db, world, owner=owner.id)
    previous = next((p for p in permissions if p.beneficiary_city_id == beneficiary.id and p.scope == body.scope), None)
    if (previous is not None and previous.allowed == body.allowed) or (previous is None and not body.allowed):
        if body.allowed and previous and catalog.alliance and db.get(AllianceRailGrant, previous.id):
            raise HTTPException(409, 'alliance_rail_conflict')
        return result(world, clock, now, body, previous.id if previous else None)
    if body.allowed:
        recipients = {p.beneficiary_city_id for p in permissions if p.allowed}
        if beneficiary.id not in recipients and len(recipients) >= catalog.rail.maximum_grants:
            raise HTTPException(409, 'rail_permission_capacity')
        if body.scope == 'network':
            state = load_state(db, world, owner, catalog)
            plots = db.scalars(select(Plot).where(Plot.world_id == world.id, Plot.city_id == owner.id,
                Plot.building == catalog.rail.facility, Plot.level > 0))
            if state.plan is None or not any(state.plan.operating_factors.get(p.number, 0) > 0 for p in plots):
                raise HTTPException(409, 'rail_station_unavailable')
    clock.revision += 1
    row = RailPermit(id=uuid5(world.id, 'rail-permit:' + str(account_id) + ':' + str(key)), world_id=world.id,
        catalog_id=world.catalog_id, owner_city_id=owner.id, owner_account_id=account_id,
        beneficiary_city_id=beneficiary.id, beneficiary_account_id=beneficiary.account_id,
        scope=body.scope, allowed=body.allowed, issued_us=at_us, revision=clock.revision)
    db.add(row)
    db.flush()
    notify(db, owner, clock, 'rail_permission_changed', row.id)
    notify(db, beneficiary, clock, 'rail_permission_changed', row.id)
    return result(world, clock, now, body, row.id)


def overview(db: Session, world: World, account_id: UUID, direction: Direction,
             offset: int, limit: int) -> list[RailPermissionView]:
    member(db, world.id, account_id)
    city = own_city(db, world.id, account_id)
    if world_catalog(db, world).rail is None:
        raise HTTPException(409, 'rail_not_active')
    rows = current(db, world, **({'owner': city.id} if direction == 'outgoing' else {'beneficiary': city.id}))
    rows.sort(key=lambda p: p.revision, reverse=True)
    return [RailPermissionView(id=p.id, owner_city_id=p.owner_city_id, beneficiary_city_id=p.beneficiary_city_id,
        scope=cast(Scope, p.scope), allowed=p.allowed, issued_us=p.issued_us, revision=p.revision) for p in rows[offset:offset+limit]]
