"""Validated host consent on the ordinary world command transaction.

No rail, supply, alliance or treaty permission substitutes for this grant.
It does not dispatch, teleport, transfer ownership or add defensive participants.
"""
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import StrictBool
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, world_clock
from app.diplomacy.reinforcement_models import ReinforcementPermit
from app.diplomacy.relations import known, latest
from app.military.service import prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, world_catalog


class SetReinforcementPermission(Command):
    provider_city_id: UUID
    allowed: StrictBool


def current(db: Session, world: World, recipient: UUID, provider: UUID) -> ReinforcementPermit | None:
    return db.scalar(select(ReinforcementPermit).where(ReinforcementPermit.world_id == world.id,
        ReinforcementPermit.recipient_city_id == recipient, ReinforcementPermit.provider_city_id == provider)
        .order_by(ReinforcementPermit.revision.desc()).limit(1))


def permitted(db: Session, world: World, recipient: City, provider: City) -> ReinforcementPermit | None:
    if (world_catalog(db, world).reinforcement is None or recipient.world_id != world.id
            or provider.world_id != world.id or recipient.account_id == provider.account_id):
        return None
    relation = latest(db, world, recipient.id, provider.id)
    if relation is not None and relation.relation in {'hostile', 'war'}:
        return None
    row = current(db, world, recipient.id, provider.id)
    return row if row is not None and row.allowed else None


def set_permission(db: Session, world: World, actor: UUID, key: UUID,
                   body: SetReinforcementPermission) -> CommandResult:
    recipient, catalog, now = prepare(db, world, actor, body)
    if catalog.reinforcement is None:
        raise HTTPException(409, 'reinforcement_not_active')
    provider = db.get(City, body.provider_city_id)
    if provider is None or provider.world_id != world.id:
        raise HTTPException(404, 'reinforcement_city_not_found')
    if provider.account_id == actor:
        raise HTTPException(409, 'reinforcement_permission_self')
    previous = current(db, world, recipient.id, provider.id)
    relation = latest(db, world, recipient.id, provider.id)
    if previous is None and relation is None and not known(db, world, recipient, provider):
        raise HTTPException(404, 'reinforcement_city_not_found')
    if body.allowed and relation is not None and relation.relation in {'hostile', 'war'}:
        raise HTTPException(409, 'reinforcement_hostile_relation')
    clock = world_clock(db, world)
    identifier = previous.id if previous else None
    if (previous is None and not body.allowed) or (previous is not None and previous.allowed == body.allowed):
        return CommandResult(world_id=world.id, clock=clock_view(clock, now),
            result={'permission_id': str(identifier) if identifier else None, 'allowed': body.allowed})
    if body.allowed:
        latest_rows = select(ReinforcementPermit.provider_city_id, ReinforcementPermit.allowed).where(
            ReinforcementPermit.world_id == world.id, ReinforcementPermit.recipient_city_id == recipient.id
            ).distinct(ReinforcementPermit.provider_city_id).order_by(
                ReinforcementPermit.provider_city_id, ReinforcementPermit.revision.desc()).subquery()
        active = db.scalar(select(func.count()).select_from(latest_rows).where(latest_rows.c.allowed.is_(True))) or 0
        if active >= catalog.reinforcement.maximum_active_grants:
            raise HTTPException(409, 'reinforcement_permission_capacity')
    clock.revision += 1
    row = ReinforcementPermit(id=uuid5(world.id, 'reinforcement-permit:'+str(actor)+':'+str(key)),
        world_id=world.id, catalog_id=world.catalog_id, recipient_city_id=recipient.id,
        recipient_account_id=actor, provider_city_id=provider.id, provider_account_id=provider.account_id,
        allowed=body.allowed, issued_us=game_time(clock, now), revision=clock.revision)
    db.add(row)
    db.flush()
    from app.diplomacy.reinforcements import wake_pair
    wake_pair(db, world, catalog, recipient.id, provider.id, game_time(clock, now))
    notify(db, recipient, clock, 'reinforcement_permission_changed', row.id)
    notify(db, provider, clock, 'reinforcement_permission_changed', row.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
        result={'permission_id': str(row.id), 'allowed': body.allowed})
