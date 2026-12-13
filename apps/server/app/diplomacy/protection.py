"""Authoritative join protection and private read-only status; no player controls."""
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.content import Catalog
from app.diplomacy.alliance_models import AllianceMember
from app.diplomacy.hostility import Party, Protection, protection_end, timestamp
from app.diplomacy.protection_models import BattleRecovery, ProtectionAnchor
from app.diplomacy.models import RelationEvent
from app.simulation.clock import game_time
from app.worlds.models import World, WorldClock


class ProtectionView(BaseModel):
    available: bool
    kind: Literal['beginner', 'recovery'] | None = None
    until_us: int | None = None
    remaining_real_us: int = 0
    forfeited_us: int | None = None


def initialize(db: Session, world: World, city: City, catalog: Catalog, clock: WorldClock, at_us: int) -> None:
    """Called only by successful city joining, under the existing world lock."""
    timestamp(at_us)
    if city.world_id != world.id or clock.world_id != world.id:
        raise ValueError('Protection requires the joining city and its own world clock')
    if catalog.protection is None:
        return
    if db.get(ProtectionAnchor, (world.id, city.id)) is not None:
        raise RuntimeError('Protection cannot be restarted by repeating city initialization')
    db.add(ProtectionAnchor(world_id=world.id, city_id=city.id, account_id=city.account_id,
        catalog_id=world.catalog_id, started_us=at_us,
        beginner_until_us=protection_end(at_us, catalog.protection.beginner_real_hours, clock.speed)))
    db.flush()


def alliance_id(db: Session, world: World, city: City, catalog: Catalog) -> UUID | None:
    if catalog.alliance is None:
        return None
    return db.scalar(select(AllianceMember.alliance_id).where(
        AllianceMember.world_id == world.id, AllianceMember.city_id == city.id))


def party(db: Session, world: World, city: City, catalog: Catalog) -> Party:
    if city.world_id != world.id or catalog.protection is None:
        raise ValueError('Player protection is not active for this world/city')
    row = db.get(ProtectionAnchor, (world.id, city.id))
    if row is None or (row.account_id, row.catalog_id) != (city.account_id, world.catalog_id):
        raise RuntimeError('Enabled city has no correctly scoped protection anchor')
    if catalog.recovery is not None:
        # World revisions order same-time battle/command boundaries. Permanent
        # beginner forfeiture survives recovery; a later war cancels older grants.
        war = db.scalar(select(RelationEvent).where(RelationEvent.world_id == world.id,
            RelationEvent.actor_city_id == city.id, RelationEvent.action.in_(['declare_war', 'hostile_dispatch']))
            .order_by(RelationEvent.world_revision.desc()).limit(1))
        recovery_end = db.scalar(select(func.max(BattleRecovery.until_us)).where(
            BattleRecovery.world_id == world.id, BattleRecovery.city_id == city.id,
            BattleRecovery.world_revision > (war.world_revision if war else 0))) or 0
        return Party(world.id, city.id, city.account_id, Protection(
            0 if war else row.beginner_until_us, recovery_end,
            forfeited_us=war.issued_us if war and not recovery_end else None),
            alliance_id(db, world, city, catalog))
    forfeited = None
    if catalog.diplomacy is not None:
        forfeited = db.scalar(select(RelationEvent.issued_us).where(RelationEvent.world_id == world.id,
            RelationEvent.actor_city_id == city.id, RelationEvent.action == 'declare_war')
            .order_by(RelationEvent.issued_us, RelationEvent.id).limit(1))
    return Party(world.id, city.id, city.account_id, Protection(row.beginner_until_us, forfeited_us=forfeited),
                 alliance_id(db, world, city, catalog))


def overview(db: Session, world: World, account_id: UUID) -> ProtectionView:
    # Local imports keep joining services independent of their own read helpers.
    from app.cities.service import own_city, world_clock
    from app.worlds.service import member, world_catalog
    member(db, world.id, account_id)
    city, catalog = own_city(db, world.id, account_id), world_catalog(db, world)
    if catalog.protection is None:
        return ProtectionView(available=False)
    clock = world_clock(db, world)
    state = party(db, world, city, catalog).protection
    now = game_time(clock, datetime.now(UTC))
    active = state.active(now)
    until = state.recovery_until_us if active == 'recovery' else state.beginner_until_us
    remaining = max(0, until-now) if active else 0
    return ProtectionView(available=True, kind=active,
        until_us=until, remaining_real_us=(remaining+clock.speed-1)//clock.speed,
        forfeited_us=state.forfeited_us)
