"""Validated ordinary-player diplomacy on the existing world command transaction."""
from typing import cast
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from app.cities.models import City
from app.cities.service import notify, own_city, world_clock
from app.diplomacy.hostility import Relation
from app.diplomacy.models import RelationEvent
from app.diplomacy.protection import alliance_id
from app.diplomacy.treaties import Action, Pair, Proposal, Treaty, canonical, transition
from app.exploration.models import Observation
from app.military.service import prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, member, world_catalog


class RelationCommand(Command):
    other_city_id: UUID
    action: Action
    expected_pair_revision: int = Field(strict=True, ge=0)
    proposal_id: UUID | None = None
    relation: Treaty | None = None


class PendingView(BaseModel):
    id: UUID
    proposer_city_id: UUID
    relation: Treaty


class RelationView(BaseModel):
    other_city_id: UUID
    other_city_name: str
    relation: Relation
    pair_revision: int
    proposal: PendingView | None


def latest(db: Session, world: World, a: UUID, b: UUID) -> RelationEvent | None:
    first, second = canonical(a, b)
    return db.scalar(select(RelationEvent).where(RelationEvent.world_id == world.id,
        RelationEvent.first_city_id == first, RelationEvent.second_city_id == second)
        .order_by(RelationEvent.pair_revision.desc()).limit(1))


def state(a: UUID, b: UUID, row: RelationEvent | None) -> Pair:
    first, second = canonical(a, b)
    if row is None:
        return Pair(first, second)
    proposal = None
    if row.proposal_id is not None:
        assert row.proposer_city_id is not None and row.proposed_relation is not None
        proposal = Proposal(row.proposal_id, row.proposer_city_id, cast(Treaty, row.proposed_relation), row.pair_revision)
    return Pair(first, second, cast(Relation, row.relation), row.pair_revision, proposal)


def known(db: Session, world: World, owner: City, other: City) -> bool:
    return db.scalar(select(Observation.x).where(Observation.world_id == world.id,
        Observation.account_id == owner.account_id,
        Observation.payload['city']['city_id'].as_string() == str(other.id)).limit(1)) is not None


def view(other: City, pair: Pair) -> RelationView:
    p = pair.proposal
    return RelationView(other_city_id=other.id, other_city_name=other.name, relation=pair.relation,
        pair_revision=pair.revision, proposal=PendingView(id=p.id, proposer_city_id=p.proposer,
            relation=p.relation) if p else None)


def command(db: Session, world: World, actor: UUID, key: UUID, body: RelationCommand) -> CommandResult:
    owner, catalog, now = prepare(db, world, actor, body)
    if catalog.diplomacy is None:
        raise HTTPException(409, 'diplomacy_not_active')
    other = db.get(City, body.other_city_id)
    if other is None or other.world_id != world.id or other.id == owner.id:
        raise HTTPException(404, 'diplomacy_city_not_found')
    previous = latest(db, world, owner.id, other.id)
    if previous is None and not known(db, world, owner, other):
        raise HTTPException(404, 'diplomacy_city_not_found')
    if body.action == 'declare_war':
        own = alliance_id(db, world, owner, catalog)
        if own is not None and own == alliance_id(db, world, other, catalog):
            raise HTTPException(409, 'diplomatic_state_conflict')
    if body.action == 'propose' and body.proposal_id is not None:
        raise HTTPException(422, 'invalid_diplomatic_action')
    current = state(owner.id, other.id, previous)
    identifier = uuid5(world.id, 'diplomacy:'+str(actor)+':'+str(key))
    proposal_id = identifier if body.action == 'propose' else body.proposal_id
    try:
        changed = transition(current, owner.id, body.action, expected_revision=body.expected_pair_revision,
            proposal_id=proposal_id, relation=body.relation)
    except ValueError as error:
        raise HTTPException(409, 'diplomatic_state_conflict') from error
    if body.action == 'propose':
        rows = select(RelationEvent).where(RelationEvent.world_id == world.id,
            or_(RelationEvent.first_city_id == owner.id, RelationEvent.second_city_id == owner.id)).distinct(
                RelationEvent.first_city_id, RelationEvent.second_city_id).order_by(
                    RelationEvent.first_city_id, RelationEvent.second_city_id, RelationEvent.pair_revision.desc()).subquery()
        # Bound active outgoing proposals, not the unbounded immutable history.
        from sqlalchemy import func
        count = db.scalar(select(func.count()).select_from(rows).where(rows.c.proposer_city_id == owner.id)) or 0
        if count >= catalog.diplomacy.maximum_pending_proposals:
            raise HTTPException(409, 'diplomatic_proposal_capacity')
    clock = world_clock(db, world)
    clock.revision += 1
    p = changed.proposal
    db.add(RelationEvent(id=identifier, world_id=world.id, catalog_id=world.catalog_id,
        first_city_id=changed.first, second_city_id=changed.second, actor_city_id=owner.id,
        actor_account_id=actor, relation=changed.relation, action=body.action, pair_revision=changed.revision,
        world_revision=clock.revision, issued_us=game_time(clock, now), proposal_id=p.id if p else None,
        proposer_city_id=p.proposer if p else None, proposed_relation=p.relation if p else None))
    db.flush()
    notify(db, owner, clock, 'diplomatic_relation_changed', identifier)
    if changed.relation in {'hostile', 'war'}:
        from app.diplomacy.reinforcements import wake_pair
        wake_pair(db, world, catalog, owner.id, other.id, game_time(clock, now))
    notify(db, other, clock, 'diplomatic_relation_changed', identifier)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={'event_id': str(identifier),
        'relation': view(other, changed).model_dump(mode='json')})


def overview(db: Session, world: World, actor: UUID, offset: int, limit: int,
             other_city_id: UUID | None = None) -> list[RelationView]:
    member(db, world.id, actor)
    owner, catalog = own_city(db, world.id, actor), world_catalog(db, world)
    if catalog.diplomacy is None:
        raise HTTPException(409, 'diplomacy_not_active')
    if not 0 <= offset <= 100000 or not 1 <= limit <= 50:
        raise ValueError('Invalid diplomatic page')
    if other_city_id is not None:
        other = db.get(City, other_city_id)
        if other is None or other.world_id != world.id or other.id == owner.id:
            raise HTTPException(404, 'diplomacy_city_not_found')
        row = latest(db, world, owner.id, other.id)
        if row is None and not known(db, world, owner, other):
            raise HTTPException(404, 'diplomacy_city_not_found')
        return [view(other, state(owner.id, other.id, row))] if offset == 0 else []
    rows = select(RelationEvent).where(RelationEvent.world_id == world.id,
        or_(RelationEvent.first_city_id == owner.id, RelationEvent.second_city_id == owner.id)).distinct(
            RelationEvent.first_city_id, RelationEvent.second_city_id).order_by(
                RelationEvent.first_city_id, RelationEvent.second_city_id, RelationEvent.pair_revision.desc()).subquery()
    event = aliased(RelationEvent, rows)
    counterpart = aliased(City)
    results = db.execute(select(event, counterpart).join(counterpart, or_(
        (counterpart.id == event.first_city_id) & (event.second_city_id == owner.id),
        (counterpart.id == event.second_city_id) & (event.first_city_id == owner.id)))
        .order_by(event.world_revision.desc()).offset(offset).limit(limit))
    return [view(city, state(owner.id, city.id, row)) for row, city in results]
