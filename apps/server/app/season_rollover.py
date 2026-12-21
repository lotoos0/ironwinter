"""Authorized rollover from an archived season."""
from typing import Literal, cast
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy.orm import Session

from app.admin.service import AdminCommand, audit, require_admin
from app.cities.service import world_clock
from app.standings import FinalStandings
from app.worlds.models import WorldSeason
from app.worlds.schemas import CommandResult, CreateWorld
from app.worlds.service import initialize_world, visible_world, world_catalog


class RolloverSeason(AdminCommand):
    name: str = Field(min_length=3, max_length=64, pattern=r"\S")


def rollover(db: Session, wid: UUID, actor: UUID, body: RolloverSeason) -> CommandResult:
    require_admin(db, actor)
    world = visible_world(db, wid, actor, lock=True)
    catalog = world_catalog(db, world)
    if world.mode != 'development' and catalog.version != 'multiplayer-1':
        raise HTTPException(403, 'development_world_required')
    season = db.get(WorldSeason, wid)
    if season is None or db.get(FinalStandings, wid) is None:
        raise HTTPException(409, 'season_not_archived')
    if season.successor_id is not None:
        raise HTTPException(409, 'season_successor_exists')
    clock = world_clock(db, world)
    if body.expected_revision is not None and body.expected_revision != clock.revision:
        raise HTTPException(409, 'revision_conflict')
    settings = CreateWorld(name=body.name, mode='public' if world.mode == 'public' else 'development',
                           ruleset='multiplayer-1' if catalog.version == 'multiplayer-1' else 'civic-progression-1',
                           reason=body.reason,
                           speed=cast(Literal[1, 5, 10], clock.speed), manual_clock=clock.paused,
                           season_days=season.days)
    result = initialize_world(db, actor, settings, catalog)
    season.successor_id = result.world_id
    audit(db, actor, wid, 'season_successor_created', body.reason, {'successor_id': str(result.world_id)})
    return result
