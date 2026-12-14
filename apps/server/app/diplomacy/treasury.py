"""Member credit transfers in the caller's locked world transaction."""
from typing import Literal
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City, Ledger
from app.cities.service import notify, own_city, settle_command, world_clock
from app.diplomacy.alliance_models import Alliance, AllianceMember, TreasuryEntry
from app.economy.engine import INVENTORY_DENOMINATOR as Q, Trace, change_stock
from app.economy.kernel import replan_city
from app.economy.persistence import load_state, save_state
from app.military.service import prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import Command, CommandResult
from app.worlds.service import clock_view, world_catalog

MAX_CREDITS = 9007199254740991


class Transfer(Command):
    alliance_id: UUID
    expected_alliance_revision: int = Field(strict=True, ge=1)
    expected_treasury_revision: int = Field(strict=True, ge=0)
    action: Literal['deposit', 'payout']
    city_id: UUID
    amount_milli: int = Field(strict=True, ge=1, le=MAX_CREDITS)


class Receipt(BaseModel):
    revision: int
    game_us: int
    actor_name: str
    city_name: str
    delta_milli: int
    balance_milli: int


class TreasuryView(BaseModel):
    alliance_id: UUID
    revision: int
    balance_milli: int
    history: list[Receipt]
    has_more: bool


def latest_entry(db: Session, wid: UUID, aid: UUID) -> TreasuryEntry | None:
    return db.scalar(select(TreasuryEntry).where(TreasuryEntry.world_id == wid,
        TreasuryEntry.alliance_id == aid).order_by(TreasuryEntry.revision.desc()).limit(1))


def history(db: Session, world: World, actor: UUID, before: int | None, limit: int) -> TreasuryView:
    db.execute(select(World.id).where(World.id == world.id).with_for_update(read=True))
    owner = own_city(db, world.id, actor)
    if world_catalog(db, world).alliance is None:
        raise HTTPException(409, 'alliances_not_active')
    member = db.get(AllianceMember, (world.id, owner.id))
    if not member:
        raise HTTPException(404, 'alliance_not_found')
    aid = member.alliance_id
    head = latest_entry(db, world.id, aid)
    query = select(TreasuryEntry).where(TreasuryEntry.world_id == world.id, TreasuryEntry.alliance_id == aid)
    if before is not None:
        query = query.where(TreasuryEntry.revision < before)
    rows = list(db.scalars(query.order_by(TreasuryEntry.revision.desc()).limit(limit + 1)))
    ids = {cid for row in rows for cid in (row.actor_id, row.city_id)}
    names = {cid: name for cid, name in db.execute(select(City.id, City.name).where(
        City.world_id == world.id, City.id.in_(ids)))}
    return TreasuryView(alliance_id=aid, revision=head.revision if head else 0,
        balance_milli=head.balance if head else 0, has_more=len(rows) > limit,
        history=[Receipt(revision=r.revision, game_us=r.game_us, actor_name=names[r.actor_id],
            city_name=names[r.city_id], delta_milli=r.delta, balance_milli=r.balance) for r in rows[:limit]])


def transfer(db: Session, world: World, actor: UUID, key: UUID, body: Transfer) -> CommandResult:
    city, catalog, now = prepare(db, world, actor, body)
    if catalog.alliance is None:
        raise HTTPException(409, 'alliances_not_active')
    member = db.get(AllianceMember, (world.id, city.id))
    if not member or member.alliance_id != body.alliance_id:
        raise HTTPException(404, 'alliance_not_found')
    row = db.get_one(Alliance, (world.id, body.alliance_id))
    deposit = body.action == 'deposit'
    if (deposit and body.city_id != city.id) or (not deposit and row.leader_id != city.id):
        raise HTTPException(403, 'treasury_forbidden')
    recipient = db.get(AllianceMember, (world.id, body.city_id))
    if not recipient or recipient.alliance_id != row.id:
        raise HTTPException(404, 'alliance_city_not_found')
    head = latest_entry(db, world.id, row.id)
    if row.revision != body.expected_alliance_revision or (head.revision if head else 0) != body.expected_treasury_revision:
        raise HTTPException(409, 'treasury_conflict')
    delta = body.amount_milli if deposit else -body.amount_milli
    balance = (head.balance if head else 0) + delta
    if not 0 <= balance <= MAX_CREDITS:
        raise HTTPException(409, 'treasury_balance_limit')
    target = db.get_one(City, body.city_id)
    if target.id != city.id and settle_command(db, world, target, catalog, now):
        raise HTTPException(409, 'catchup_pending')
    clock = world_clock(db, world)
    at = game_time(clock, now)
    state = load_state(db, world, target, catalog)
    if state.time_us != at or state.plan is None:
        raise HTTPException(409, 'catchup_pending')
    if deposit and state.stocks['credits'] < delta * Q:
        raise HTTPException(409, 'insufficient_resources')
    if not deposit and state.plan.capacities['credits'] - state.total('credits') < -delta * Q:
        raise HTTPException(409, 'treasury_capacity')
    reason = 'treasury_' + body.action
    trace = Trace()
    change_stock(state, 'credits', -delta * Q, reason, trace)
    correlation = uuid5(world.id, f'treasury:{actor}:{key}')
    save_state(db, world, target, catalog, state, trace, correlation)
    ledger = db.execute(select(Ledger.id).where(Ledger.world_id == world.id, Ledger.city_id == target.id,
        Ledger.game_us == at, Ledger.resource == 'credits', Ledger.correlation_id == correlation,
        Ledger.reason == reason)).scalar_one()
    replan_city(db, world, target, catalog)
    clock.revision += 1
    db.flush()
    db.add(TreasuryEntry(world_id=world.id, alliance_id=row.id, revision=clock.revision,
        roster_revision=row.revision, actor_id=city.id, account_id=actor, city_id=target.id,
        game_us=at, ledger_id=ledger, delta=delta, balance=balance))
    db.flush()
    notify(db, city, clock, 'treasury_changed', row.id)
    if target.id != city.id:
        notify(db, target, clock, 'treasury_changed', row.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now),
        result={'alliance_id': str(row.id), 'treasury_revision': clock.revision,
                'delta_milli': delta, 'balance_milli': balance})
