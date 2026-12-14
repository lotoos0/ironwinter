"""Member-specific rail access. Leaving ends only the still-current bound grant."""
from typing import cast
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, world_clock
from app.diplomacy.alliance_models import Alliance, AllianceMember, AllianceRailGrant
from app.logistics.models import RailPermit
from app.logistics.permissions import Scope, SetRailPermission, apply_permission
from app.military.service import prepare
from app.worlds.models import World
from app.worlds.schemas import CommandResult


class ShareRail(SetRailPermission):
    alliance_id: UUID
    expected_alliance_revision: int = Field(strict=True, ge=1)
    expected_permission_id: UUID | None


class RailShare(BaseModel):
    permit_id: UUID
    owner: UUID
    beneficiary: UUID
    scope: Scope
    bound: bool


def active(db: Session, world: World, city: UUID, peers: set[UUID]) -> list[RailShare]:
    p = RailPermit
    latest = select(p.id).where(p.world_id == world.id, or_(
        (p.owner_city_id == city) & p.beneficiary_city_id.in_(peers),
        (p.beneficiary_city_id == city) & p.owner_city_id.in_(peers))
    ).distinct(p.owner_city_id, p.beneficiary_city_id, p.scope).order_by(
        p.owner_city_id, p.beneficiary_city_id, p.scope, p.revision.desc()).subquery()
    rows = db.execute(select(p, AllianceRailGrant.permit_id).join(latest, latest.c.id == p.id)
        .outerjoin(AllianceRailGrant, AllianceRailGrant.permit_id == p.id)
        .where(p.allowed).order_by(p.revision))
    return [RailShare(permit_id=row.id, owner=row.owner_city_id, beneficiary=row.beneficiary_city_id,
        scope=cast(Scope, row.scope), bound=bound is not None) for row, bound in rows]


def change(db: Session, world: World, actor: UUID, key: UUID, body: ShareRail) -> CommandResult:
    owner, catalog, now = prepare(db, world, actor, body)
    if catalog.alliance is None:
        raise HTTPException(409, 'alliances_not_active')
    for cid in (owner.id, body.beneficiary_city_id):
        membership = db.get(AllianceMember, (world.id, cid))
        if not membership or membership.alliance_id != body.alliance_id:
            raise HTTPException(404, 'alliance_not_found')
    alliance = db.get_one(Alliance, (world.id, body.alliance_id))
    if alliance.revision != body.expected_alliance_revision:
        raise HTTPException(409, 'alliance_conflict')
    previous = next((p for p in active(db, world, owner.id, {body.beneficiary_city_id})
                     if p.owner == owner.id and p.scope == body.scope), None)
    if (body.allowed and (previous or body.expected_permission_id is not None)) or (
            not body.allowed and (not previous or not previous.bound or previous.permit_id != body.expected_permission_id)):
        raise HTTPException(409, 'alliance_rail_conflict')
    result = apply_permission(db, world, owner, catalog, now, key, body)
    if body.allowed:
        db.add(AllianceRailGrant(permit_id=UUID(str(result.result['permission_id'])),
            world_id=world.id, alliance_id=alliance.id, roster_revision=alliance.revision))
        db.flush()
    return result


def expire(db: Session, world: World, departing: UUID, peers: set[UUID], at: int) -> None:
    clock = world_clock(db, world)
    for grant in active(db, world, departing, peers):
        if not grant.bound:
            continue
        owner = db.get_one(City, grant.owner)
        beneficiary = db.get_one(City, grant.beneficiary)
        clock.revision += 1
        identifier = uuid5(grant.permit_id, 'alliance-departure')
        db.add(RailPermit(id=identifier, world_id=world.id, catalog_id=world.catalog_id,
            owner_city_id=owner.id, owner_account_id=owner.account_id, beneficiary_city_id=beneficiary.id,
            beneficiary_account_id=beneficiary.account_id, scope=grant.scope, allowed=False,
            issued_us=at, revision=clock.revision))
        notify(db, owner, clock, 'rail_permission_changed', identifier)
        notify(db, beneficiary, clock, 'rail_permission_changed', identifier)
    db.flush()
