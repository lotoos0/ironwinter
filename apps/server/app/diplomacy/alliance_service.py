"""Alliance membership commands serialized by the existing account/world locks."""
from unicodedata import normalize
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, world_clock
from app.diplomacy.alliance_models import Alliance, AllianceEvent, AllianceInvite, AllianceMember
from app.diplomacy.alliance_rail import expire
from app.diplomacy.alliances import Action, Invitation, Roster, transition
from app.diplomacy.relations import known, latest
from app.diplomacy.treasury import latest_entry
from app.military.service import prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, execute_command, visible_world


class FoundAlliance(Command):
    name: str = Field(min_length=3, max_length=48)


class ChangeAlliance(Command):
    alliance_id: UUID
    expected_alliance_revision: int = Field(strict=True, ge=1)
    action: Action
    target_id: UUID | None = None
    invitation_id: UUID | None = None


def load_roster(db: Session, row: Alliance, capacity: int) -> Roster:
    members = list(db.scalars(select(AllianceMember).where(
        AllianceMember.world_id == row.world_id, AllianceMember.alliance_id == row.id)))
    invites = db.scalars(select(AllianceInvite).where(AllianceInvite.world_id == row.world_id,
        AllianceInvite.alliance_id == row.id).order_by(AllianceInvite.id))
    return Roster(row.world_id, row.id, row.leader_id, frozenset(m.city_id for m in members),
        frozenset(m.city_id for m in members if m.officer),
        tuple(Invitation(i.id, i.issuer_id, i.recipient_id) for i in invites),
        row.revision, capacity, row.disbanded)


def persist(db: Session, world: World, city: City, at: int, row: Alliance, before: Roster | None,
            after: Roster, action: str, target: UUID | None = None, invite: UUID | None = None) -> None:
    clock = world_clock(db, world)
    clock.revision += 1
    row.leader_id, row.revision, row.disbanded = after.leader, after.revision, after.disbanded
    db.add(row)
    db.flush()
    old = before.members if before else frozenset()
    previous = before.invitations if before else ()
    for item in previous:
        if item not in after.invitations:
            db.delete(db.get_one(AllianceInvite, (world.id, item.id)))
    db.flush()
    for cid in old - after.members:
        db.delete(db.get_one(AllianceMember, (world.id, cid)))
    for cid in after.members - old:
        db.add(AllianceMember(world_id=world.id, alliance_id=row.id, city_id=cid, officer=False))
    if before:
        for cid in (before.officers ^ after.officers) & after.members:
            db.get_one(AllianceMember, (world.id, cid)).officer = cid in after.officers
    db.flush()
    for item in after.invitations:
        if item not in previous:
            invite = item.id
            db.add(AllianceInvite(world_id=world.id, alliance_id=row.id, id=item.id,
                issuer_id=item.issuer, recipient_id=item.recipient))
    db.add(AllianceEvent(world_id=world.id, alliance_id=row.id, revision=after.revision,
        world_revision=clock.revision, issued_us=at, actor_id=city.id, account_id=city.account_id,
        action=action, target_id=target, invitation_id=invite))
    db.flush()
    notify(db, city, clock, 'alliance_changed', row.id)


def apply(db: Session, world: World, actor: UUID, key: UUID, body: FoundAlliance | ChangeAlliance) -> CommandResult:
    city, catalog, now = prepare(db, world, actor, body)
    if catalog.alliance is None:
        raise HTTPException(409, 'alliances_not_active')
    capacity = catalog.alliance.maximum_members
    clock = world_clock(db, world)
    at = game_time(clock, now)
    membership = db.get(AllianceMember, (world.id, city.id))
    if isinstance(body, FoundAlliance):
        name = ' '.join(normalize('NFKC', body.name).split())
        if not 3 <= len(name) <= 48 or not name.isprintable():
            raise HTTPException(422, 'invalid_alliance_name')
        if membership or db.scalar(select(Alliance.id).where(
                Alliance.world_id == world.id, Alliance.name_key == name.casefold())):
            raise HTTPException(409, 'alliance_conflict')
        aid = uuid5(world.id, f'alliance:{actor}:{key}')
        row = Alliance(world_id=world.id, id=aid, name=name, name_key=name.casefold(), catalog_id=world.catalog_id)
        after = Roster(world.id, aid, city.id, frozenset({city.id}), capacity=capacity)
        persist(db, world, city, at, row, None, after, 'create')
    else:
        if body.action in ('accept', 'decline'):
            offer = db.get(AllianceInvite, (world.id, body.invitation_id)) if body.invitation_id else None
            if not offer or offer.recipient_id != city.id or offer.alliance_id != body.alliance_id:
                raise HTTPException(404, 'alliance_not_found')
            if membership:
                raise HTTPException(409, 'alliance_conflict')
        elif not membership or membership.alliance_id != body.alliance_id:
            raise HTTPException(404, 'alliance_not_found')
        row = db.get_one(Alliance, (world.id, body.alliance_id))
        before = load_roster(db, row, capacity)
        try:
            after = transition(before, city.id, body.action, expected_revision=body.expected_alliance_revision,
                target=body.target_id, invitation_id=body.invitation_id)
        except ValueError as error:
            raise HTTPException(409, 'alliance_conflict') from error
        if body.action == 'disband':
            head = latest_entry(db, world.id, row.id)
            if head and head.balance:
                raise HTTPException(409, 'treasury_not_empty')
        if body.action in ('invite', 'accept'):
            candidate = city
            if body.action == 'invite':
                assert body.target_id is not None
                target = db.get(City, body.target_id)
                if not target or target.world_id != world.id or not known(db, world, city, target):
                    raise HTTPException(404, 'alliance_city_not_found')
                if db.get(AllianceMember, (world.id, target.id)):
                    raise HTTPException(409, 'alliance_conflict')
                candidate = target
            for cid in before.members:
                pair = latest(db, world, candidate.id, cid)
                if pair and pair.relation in ('hostile', 'war'):
                    raise HTTPException(409, 'alliance_conflict')
        for departing in before.members - after.members:
            if after.members:
                expire(db, world, departing, set(after.members), at)
        persist(db, world, city, at, row, before, after, body.action, body.target_id, body.invitation_id)
    if isinstance(body, FoundAlliance) or body.action == 'accept':
        # A later departure must not revive offers from a previous membership.
        others = list(db.scalars(select(AllianceInvite).where(AllianceInvite.world_id == world.id,
            AllianceInvite.recipient_id == city.id).order_by(AllianceInvite.id)))
        for other in others:
            rival = db.get_one(Alliance, (world.id, other.alliance_id))
            current = load_roster(db, rival, capacity)
            declined = transition(current, city.id, 'decline', expected_revision=current.revision,
                                  invitation_id=other.id)
            persist(db, world, city, at, rival, current, declined, 'decline', invite=other.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
        result={'alliance_id': str(row.id), 'alliance_revision': after.revision})


def command(db: Session, wid: UUID, actor: UUID, key: UUID, body: FoundAlliance | ChangeAlliance) -> CommandResult:
    return execute_command(db, actor, key, ['alliance', str(wid), body.model_dump(mode='json')],
        lambda: apply(db, visible_world(db, wid, actor, lock=True), actor, key, body))
