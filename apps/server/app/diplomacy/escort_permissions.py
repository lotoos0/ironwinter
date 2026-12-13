"""Convoy owner consent on the standard locked/idempotent world transaction."""
from typing import Literal
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, StrictBool
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.cities.models import City
from app.cities.service import notify, own_city, world_clock
from app.diplomacy.escort_models import EscortPermit
from app.diplomacy.relations import known, latest
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.logistics.supply_models import SupplyDelivery
from app.market.models import MarketOrder
from app.military.service import prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, member, world_catalog

CONVOYS = {'market_delivery', 'field_supply', 'outpost_found', 'outpost_supply', 'outpost_collect', 'outpost_upgrade'}


class SetEscortPermission(Command):
    convoy_mission_id: UUID
    provider_city_id: UUID
    allowed: StrictBool


class EscortPermissionView(BaseModel):
    id: UUID
    convoy_mission_id: UUID
    other_city_id: UUID
    other_city_name: str
    allowed: bool
    issued_us: int
    revision: int


def permissions(db: Session, world: World, actor: UUID, direction: Literal['incoming', 'outgoing'],
                offset: int = 0, limit: int = 25, *, active_only: bool = False) -> list[EscortPermissionView]:
    member(db, world.id, actor)
    city = own_city(db, world.id, actor)
    if world_catalog(db, world).escort is None:
        raise HTTPException(409, 'escort_not_active')
    if (direction not in {'incoming', 'outgoing'} or type(offset) is not int or not 0 <= offset <= 10000
            or type(limit) is not int or not 1 <= limit <= 100):
        raise HTTPException(422, 'invalid_pagination')
    incoming = direction == 'incoming'
    own = EscortPermit.provider_city_id if incoming else EscortPermit.owner_city_id
    rows = select(EscortPermit.id).where(EscortPermit.world_id == world.id, own == city.id).distinct(
        EscortPermit.convoy_mission_id, EscortPermit.provider_city_id).order_by(
            EscortPermit.convoy_mission_id, EscortPermit.provider_city_id, EscortPermit.revision.desc()).subquery()
    other = aliased(City)
    other_id = EscortPermit.owner_city_id if incoming else EscortPermit.provider_city_id
    query = select(EscortPermit, other.id, other.name).join(rows, rows.c.id == EscortPermit.id).join(other,
        (other.world_id == EscortPermit.world_id) & (other.id == other_id)).order_by(
            EscortPermit.revision.desc(), EscortPermit.id)
    if active_only:
        # Filter after selecting the latest record so revocation cannot revive a prior grant.
        query = query.join(Mission, (Mission.world_id == EscortPermit.world_id) &
            (Mission.id == EscortPermit.convoy_mission_id)).where(EscortPermit.allowed.is_(True),
            Mission.status != 'completed', Mission.recall_requested_us.is_(None))
    query = query.offset(offset).limit(limit)
    # Latest facts are filtered to participation BEFORE pagination. No army,
    # stocks, coordinates, route or other account identifiers are projected.
    return [EscortPermissionView(id=row.id, convoy_mission_id=row.convoy_mission_id, other_city_id=cid,
        other_city_name=name, allowed=row.allowed, issued_us=row.issued_us, revision=row.revision)
        for row, cid, name in db.execute(query)]


def current(db: Session, world: World, mission_id: UUID, provider_id: UUID) -> EscortPermit | None:
    return db.scalar(select(EscortPermit).where(EscortPermit.world_id == world.id,
        EscortPermit.convoy_mission_id == mission_id, EscortPermit.provider_city_id == provider_id)
        .order_by(EscortPermit.revision.desc()).limit(1))


def transport(db: Session, world: World, target: Mission) -> bool:
    if target.world_id != world.id or target.catalog_id != world.catalog_id or target.kind not in CONVOYS:
        return False
    decode(target)  # Existing immutable original/return route integrity checks.
    if target.kind == 'market_delivery':
        return db.scalar(select(MarketOrder.id).where(MarketOrder.world_id == world.id,
            MarketOrder.mission_id == target.id, MarketOrder.seller_city_id == target.city_id,
            MarketOrder.seller_account_id == target.account_id)) is not None
    if target.kind == 'field_supply':
        delivery = db.get(SupplyDelivery, target.id)
        return delivery is not None and (
            delivery.world_id, delivery.catalog_id, delivery.city_id, delivery.account_id, delivery.courier_kind
        ) == (world.id, world.catalog_id, target.city_id, target.account_id, target.kind)
    # Existing owned mission kind/outpost identity and operation provenance are
    # retained; no scout/attack/reinforcement may masquerade as a convoy.
    return target.kind == 'outpost_found' or target.outpost_id is not None


def permitted(db: Session, world: World, target: Mission, provider: City) -> EscortPermit | None:
    if (world_catalog(db, world).escort is None or provider.world_id != world.id
            or not transport(db, world, target) or target.status == 'completed' or target.recall_requested_us is not None):
        return None
    relation = latest(db, world, target.city_id, provider.id) if target.city_id != provider.id else None
    if relation is not None and relation.relation in {'hostile', 'war'}:
        return None
    row = current(db, world, target.id, provider.id)
    return row if row is not None and row.allowed else None


def set_permission(db: Session, world: World, actor: UUID, key: UUID, body: SetEscortPermission) -> CommandResult:
    city, catalog, now = prepare(db, world, actor, body)
    if catalog.escort is None:
        raise HTTPException(409, 'escort_not_active')
    target = db.get(Mission, body.convoy_mission_id)
    if target is None or (target.world_id, target.city_id, target.account_id) != (world.id, city.id, actor):
        raise HTTPException(404, 'mission_not_found')
    if not transport(db, world, target):
        raise HTTPException(409, 'escort_convoy_unavailable')
    provider = db.get(City, body.provider_city_id)
    if provider is None or provider.world_id != world.id:
        raise HTTPException(404, 'escort_city_not_found')
    previous = current(db, world, target.id, provider.id)
    relation = latest(db, world, city.id, provider.id) if city.id != provider.id else None
    if provider.id != city.id and previous is None and relation is None and not known(db, world, city, provider):
        raise HTTPException(404, 'escort_city_not_found')
    if body.allowed and (target.status == 'completed' or target.recall_requested_us is not None):
        raise HTTPException(409, 'escort_convoy_unavailable')
    if body.allowed and relation is not None and relation.relation in {'hostile', 'war'}:
        raise HTTPException(409, 'escort_hostile_relation')
    clock = world_clock(db, world)
    identifier = previous.id if previous else None
    if (previous is None and not body.allowed) or (previous is not None and previous.allowed == body.allowed):
        return CommandResult(world_id=world.id, clock=clock_view(clock, now),
            result={'permission_id': str(identifier) if identifier else None, 'allowed': body.allowed})
    if body.allowed:
        latest_rows = select(EscortPermit.convoy_mission_id, EscortPermit.provider_city_id, EscortPermit.allowed).where(
            EscortPermit.world_id == world.id, EscortPermit.owner_city_id == city.id).distinct(
                EscortPermit.convoy_mission_id, EscortPermit.provider_city_id).order_by(
                    EscortPermit.convoy_mission_id, EscortPermit.provider_city_id, EscortPermit.revision.desc()).subquery()
        active = db.scalar(select(func.count()).select_from(latest_rows).join(Mission,
            (Mission.world_id == world.id) & (Mission.id == latest_rows.c.convoy_mission_id)).where(
                latest_rows.c.allowed.is_(True), Mission.status != 'completed', Mission.recall_requested_us.is_(None))) or 0
        if active >= catalog.escort.maximum_active_grants:
            raise HTTPException(409, 'escort_permission_capacity')
    clock.revision += 1
    db.flush([clock])
    row = EscortPermit(id=uuid5(world.id, 'escort-permit:'+str(actor)+':'+str(key)),
        world_id=world.id, catalog_id=world.catalog_id, convoy_mission_id=target.id, convoy_kind=target.kind,
        owner_city_id=city.id, owner_account_id=actor, provider_city_id=provider.id, provider_account_id=provider.account_id,
        allowed=body.allowed, issued_us=game_time(clock, now), revision=clock.revision)
    db.add(row)
    db.flush()
    notify(db, city, clock, 'escort_permission_changed', row.id)
    if provider.id != city.id:
        notify(db, provider, clock, 'escort_permission_changed', row.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
        result={'permission_id': str(row.id), 'allowed': body.allowed})
