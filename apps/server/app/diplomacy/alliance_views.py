"""Private roster and invitation projections. No public alliance directory."""
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import own_city
from app.diplomacy.alliance_intel import ReportView, reports
from app.diplomacy.alliance_models import Alliance, AllianceInvite, AllianceMember
from app.diplomacy.alliance_rail import RailShare, active
from app.diplomacy.alliances import Role
from app.worlds.models import World
from app.worlds.service import world_catalog


class MemberView(BaseModel):
    city_id: UUID
    city_name: str
    role: Role


class InvitationView(BaseModel):
    invitation_id: UUID
    alliance_id: UUID
    alliance_name: str
    alliance_revision: int
    other_city_id: UUID
    other_city_name: str


class RosterView(BaseModel):
    alliance_id: UUID
    name: str
    revision: int
    members: list[MemberView]
    outgoing: list[InvitationView]
    reports: list[ReportView]
    rail: list[RailShare] | None


class AllianceView(BaseModel):
    maximum_members: int
    roster: RosterView | None
    incoming: list[InvitationView]


def overview(db: Session, world: World, actor: UUID, offset: int, limit: int) -> AllianceView:
    if not 0 <= offset <= 100000 or not 1 <= limit <= 50:
        raise ValueError('Invalid invitation page')
    # Serialize the authorization check and member projection against removal,
    # while allowing other readers of the same world to proceed.
    db.execute(select(World.id).where(World.id == world.id).with_for_update(read=True))
    owner = own_city(db, world.id, actor)
    catalog = world_catalog(db, world)
    rules = catalog.alliance
    if rules is None:
        raise HTTPException(409, 'alliances_not_active')
    membership = db.get(AllianceMember, (world.id, owner.id))
    if membership is None:
        incoming = db.execute(select(AllianceInvite, Alliance, City).select_from(AllianceInvite)
            .join(Alliance, (Alliance.world_id == AllianceInvite.world_id) &
                  (Alliance.id == AllianceInvite.alliance_id))
            .join(City, (City.world_id == AllianceInvite.world_id) & (City.id == AllianceInvite.issuer_id))
            .where(AllianceInvite.world_id == world.id, AllianceInvite.recipient_id == owner.id)
            .order_by(AllianceInvite.id).offset(offset).limit(limit))
        return AllianceView(maximum_members=rules.maximum_members, roster=None,
            incoming=[InvitationView(invitation_id=i.id, alliance_id=a.id, alliance_name=a.name,
                alliance_revision=a.revision, other_city_id=c.id, other_city_name=c.name) for i, a, c in incoming])

    alliance = db.get_one(Alliance, (world.id, membership.alliance_id))
    rows = db.execute(select(AllianceMember, City).join(City)
        .where(AllianceMember.world_id == world.id, AllianceMember.alliance_id == alliance.id)
        .order_by(AllianceMember.city_id).limit(rules.maximum_members))
    members = [MemberView(city_id=c.id, city_name=c.name,
        role='leader' if c.id == alliance.leader_id else 'officer' if m.officer else 'member') for m, c in rows]
    outgoing: list[InvitationView] = []
    if owner.id == alliance.leader_id or membership.officer:
        query = select(AllianceInvite, City).join(City).where(
            AllianceInvite.world_id == world.id, AllianceInvite.alliance_id == alliance.id)
        if owner.id != alliance.leader_id:
            query = query.where(AllianceInvite.issuer_id == owner.id)
        outgoing = [InvitationView(invitation_id=i.id, alliance_id=alliance.id, alliance_name=alliance.name,
            alliance_revision=alliance.revision, other_city_id=c.id, other_city_name=c.name)
            for i, c in db.execute(query.order_by(AllianceInvite.id).limit(rules.maximum_members))]
    return AllianceView(maximum_members=rules.maximum_members, incoming=[], roster=RosterView(
        alliance_id=alliance.id, name=alliance.name, revision=alliance.revision, members=members, outgoing=outgoing,
        rail=active(db, world, owner.id, {m.city_id for m in members}) if catalog.rail else None,
        reports=reports(db, alliance, owner.id, rules.maximum_members)))
