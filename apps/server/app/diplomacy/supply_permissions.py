"""Reusable validated consent commands; callers own the standard world transaction."""
from typing import Literal
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, StrictBool
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.cities.models import City
from app.cities.service import notify, own_city, world_clock
from app.diplomacy.supply_models import SupplyPermit
from app.exploration.missions import Mission
from app.military.service import prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, member, world_catalog


class SetSupplyPermission(Command):
    recipient_id: UUID
    beneficiary_city_id: UUID
    allowed: StrictBool


class SupplyPermissionView(BaseModel):
    id: UUID
    recipient_id: UUID
    owner_city_id: UUID
    beneficiary_city_id: UUID
    owner_city_name: str
    beneficiary_city_name: str
    allowed: bool
    issued_us: int
    revision: int


class SupplyRecipientView(BaseModel):
    recipient_id: UUID
    owner_city_id: UUID
    owner_city_name: str


def current(db: Session, world: World, *, owner: UUID | None = None,
            beneficiary: UUID | None = None) -> list[SupplyPermit]:
    query = select(SupplyPermit).where(SupplyPermit.world_id == world.id)
    if owner is not None:
        query = query.where(SupplyPermit.owner_city_id == owner)
    if beneficiary is not None:
        query = query.where(SupplyPermit.beneficiary_city_id == beneficiary)
    return list(db.scalars(query.distinct(SupplyPermit.recipient_id, SupplyPermit.beneficiary_city_id)
        .order_by(SupplyPermit.recipient_id, SupplyPermit.beneficiary_city_id, SupplyPermit.revision.desc())))


def allowed(db: Session, world: World, target: Mission, supplier: City) -> bool:
    if (target.world_id != world.id or supplier.world_id != world.id
            or target.catalog_id != world.catalog_id or target.status == 'completed'
            or target.kind == 'field_supply' or target.recall_requested_us is not None):
        return False
    if (target.city_id, target.account_id) == (supplier.id, supplier.account_id):
        return True
    return grant(db, world, target, supplier) is not None


def grant(db: Session, world: World, target: Mission, supplier: City) -> SupplyPermit | None:
    if target.world_id != world.id or supplier.world_id != world.id or target.catalog_id != world.catalog_id:
        return None
    catalog = world_catalog(db, world)
    if catalog.field_supply is None or catalog.field_supply.friendly is None:
        return None
    row = db.scalar(select(SupplyPermit).where(SupplyPermit.world_id == world.id,
        SupplyPermit.recipient_id == target.id, SupplyPermit.beneficiary_city_id == supplier.id)
        .order_by(SupplyPermit.revision.desc()).limit(1))
    return row if row is not None and row.allowed else None


def set_permission(db: Session, world: World, account_id: UUID, key: UUID,
                   body: SetSupplyPermission) -> CommandResult:
    owner, catalog, now = prepare(db, world, account_id, body)
    if catalog.field_supply is None or catalog.field_supply.friendly is None:
        raise HTTPException(409, 'friendly_supply_not_active')
    target = db.get(Mission, body.recipient_id)
    if target is None or (target.world_id, target.city_id, target.account_id) != (
            world.id, owner.id, account_id):
        raise HTTPException(404, 'mission_not_found')
    beneficiary = db.get(City, body.beneficiary_city_id)
    if beneficiary is None or beneficiary.world_id != world.id:
        raise HTTPException(404, 'supply_city_not_found')
    if beneficiary.id == owner.id:
        raise HTTPException(409, 'supply_permission_self')
    if body.allowed and (target.status == 'completed' or target.kind == 'field_supply'
            or target.recall_requested_us is not None):
        raise HTTPException(409, 'field_supply_recipient_unavailable')
    previous = db.scalar(select(SupplyPermit).where(SupplyPermit.world_id == world.id,
        SupplyPermit.recipient_id == target.id, SupplyPermit.beneficiary_city_id == beneficiary.id)
        .order_by(SupplyPermit.revision.desc()).limit(1))
    identifier = previous.id if previous else None
    clock = world_clock(db, world)
    if (previous is not None and previous.allowed == body.allowed) or (previous is None and not body.allowed):
        return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={'permission_id': str(identifier)
            if identifier else None, 'allowed': body.allowed})
    if body.allowed:
        latest = select(SupplyPermit.recipient_id, SupplyPermit.beneficiary_city_id, SupplyPermit.allowed).where(
            SupplyPermit.world_id == world.id, SupplyPermit.owner_city_id == owner.id).distinct(
                SupplyPermit.recipient_id, SupplyPermit.beneficiary_city_id).order_by(
                    SupplyPermit.recipient_id, SupplyPermit.beneficiary_city_id, SupplyPermit.revision.desc()).subquery()
        active = db.scalar(select(func.count()).select_from(latest).join(Mission,
            Mission.id == latest.c.recipient_id).where(latest.c.allowed.is_(True),
                Mission.status != 'completed', Mission.recall_requested_us.is_(None))) or 0
        if active >= catalog.field_supply.friendly.maximum_active_grants:
            raise HTTPException(409, 'supply_permission_capacity')
    clock.revision += 1
    row = SupplyPermit(id=uuid5(world.id, 'supply-permit:'+str(account_id)+':'+str(key)),
        world_id=world.id, catalog_id=world.catalog_id, recipient_id=target.id, recipient_kind=target.kind,
        owner_city_id=owner.id, owner_account_id=account_id, beneficiary_city_id=beneficiary.id,
        beneficiary_account_id=beneficiary.account_id, allowed=body.allowed,
        issued_us=game_time(clock, now), revision=clock.revision)
    db.add(row)
    db.flush()
    notify(db, owner, clock, 'supply_permission_changed', row.id)
    notify(db, beneficiary, clock, 'supply_permission_changed', row.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
        result={'permission_id': str(row.id), 'allowed': body.allowed})


def overview(db: Session, world: World, account_id: UUID, direction: Literal['incoming', 'outgoing'],
             offset: int = 0, limit: int = 25) -> list[SupplyPermissionView]:
    member(db, world.id, account_id)
    city = own_city(db, world.id, account_id)
    catalog = world_catalog(db, world)
    if catalog.field_supply is None or catalog.field_supply.friendly is None:
        raise HTTPException(409, 'friendly_supply_not_active')
    if direction not in {'incoming', 'outgoing'} or not 0 <= offset <= 100000 or not 1 <= limit <= 50:
        raise ValueError('Invalid supply permission page')
    query = select(SupplyPermit).where(SupplyPermit.world_id == world.id,
        (SupplyPermit.owner_city_id if direction == 'outgoing' else SupplyPermit.beneficiary_city_id) == city.id)
    latest = query.distinct(SupplyPermit.recipient_id, SupplyPermit.beneficiary_city_id).order_by(
        SupplyPermit.recipient_id, SupplyPermit.beneficiary_city_id, SupplyPermit.revision.desc()).subquery()
    owner, beneficiary = aliased(City), aliased(City)
    rows = db.execute(select(latest.c.id, latest.c.recipient_id, latest.c.owner_city_id,
        latest.c.beneficiary_city_id, latest.c.allowed, latest.c.issued_us, latest.c.revision,
        owner.name.label('owner_city_name'), beneficiary.name.label('beneficiary_city_name'))
        .join(owner, owner.id == latest.c.owner_city_id).join(beneficiary, beneficiary.id == latest.c.beneficiary_city_id)
        .order_by(latest.c.revision.desc()).offset(offset).limit(limit))
    return [SupplyPermissionView.model_validate(row._mapping) for row in rows]


def recipients(db: Session, world: World, account_id: UUID, offset: int = 0,
               limit: int = 25) -> list[SupplyRecipientView]:
    # Filtering precedes pagination: revoked/completed/recalling permissions
    # never turn into arbitrary mission lookup or fresh private intelligence.
    member(db, world.id, account_id)
    supplier = own_city(db, world.id, account_id)
    catalog = world_catalog(db, world)
    if catalog.field_supply is None or catalog.field_supply.friendly is None:
        raise HTTPException(409, 'friendly_supply_not_active')
    if not 0 <= offset <= 100000 or not 1 <= limit <= 50:
        raise ValueError('Invalid supply recipient page')
    latest = select(SupplyPermit.recipient_id, SupplyPermit.allowed, SupplyPermit.revision).where(
        SupplyPermit.world_id == world.id, SupplyPermit.beneficiary_city_id == supplier.id).distinct(
            SupplyPermit.recipient_id).order_by(SupplyPermit.recipient_id, SupplyPermit.revision.desc()).subquery()
    rows = db.execute(select(Mission.id, City.id, City.name).select_from(latest)
        .join(Mission, Mission.id == latest.c.recipient_id).join(City, City.id == Mission.city_id)
        .where(latest.c.allowed.is_(True), Mission.world_id == world.id, Mission.catalog_id == world.catalog_id,
            Mission.status != 'completed', Mission.recall_requested_us.is_(None))
        .order_by(latest.c.revision.desc()).offset(offset).limit(limit))
    return [SupplyRecipientView(recipient_id=mid, owner_city_id=cid, owner_city_name=name) for mid, cid, name in rows]
