"""Actual owned-army quote path; explicit source/force/clock boundary fixtures."""
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.cities.models import City, Ledger
from app.content import Catalog, load_catalog
from app.database import sessions
from app.exploration.mission_schemas import DispatchScout
from app.exploration.mission_service import quoted_plan
from app.exploration.models import CityPosition
from app.military.models import Army
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import prepared


def setup(operator, attacker, defender, *, enabled=True, maximum=3600, active=16):
    base = load_catalog('interception-1' if enabled else 'commander-capture-1')
    if enabled and (maximum, active) != (3600, 16):
        data = base.model_dump(exclude_unset=True)
        data['version'] = f'interception-patrol-quote-{maximum}-{active}-fixture'
        data['interception'] = {'algorithm': 'interception-1', 'maximum_active_orders': active,
            'maximum_patrol_seconds': maximum}
        base = Catalog.model_validate(data)
    with patch('app.worlds.service.load_catalog', return_value=base):
        return prepared(operator, attacker, defender)


def context(db, wid, cid, aid):
    world, city = db.get(World, wid), db.get(City, cid)
    position = db.get(CityPosition, (wid, cid))
    body = DispatchScout(army_id=aid, x=position.x+1, y=position.y)
    return world, city, world_catalog(db, world), body, db.get(WorldClock, wid).game_us


def counters(db, wid, aid):
    return (db.get(WorldClock, wid).revision, db.get(Army, aid).status,
        db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid)))


def test_native_quote_uses_owned_frozen_capabilities_and_includes_paid_hold_without_writes():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, did, aid = setup(operator, attacker, defender)
        with sessions() as db:
            args = context(db, wid, cid, aid)
            before = counters(db, wid, aid)
            ordinary = quoted_plan(db, *args)
            assert quoted_plan(db, *args, patrol_seconds=0) == ordinary
            patrol = quoted_plan(db, *args, patrol_seconds=3600)
            assert patrol.points == ordinary.points and patrol.modifiers == ordinary.modifiers
            assert patrol.durations_us[:patrol.turn_index] == ordinary.durations_us[:ordinary.turn_index]
            assert patrol.costs['food'] > ordinary.costs['food']
            assert counters(db, wid, aid) == before
            for seconds in [True, -1, 3601]:
                with pytest.raises(HTTPException) as denied:
                    quoted_plan(db, *args, patrol_seconds=seconds)
                assert denied.value.status_code == 422 and denied.value.detail == 'interception_patrol_bounds'
            foreign = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == did, Army.kind == 'garrison'))
            world, city, catalog, body, now = args
            with pytest.raises(HTTPException) as denied:
                quoted_plan(db, world, city, catalog, body.model_copy(update={'army_id': foreign}), now, patrol_seconds=60)
            assert denied.value.status_code == 404
            assert counters(db, wid, aid) == before
        assert command(attacker, f'/{wid}/missions/scout', {'army_id': str(aid), 'x': 1, 'y': 1,
            'patrol_seconds': 3600}).status_code == 422


def test_legacy_world_cannot_request_even_a_zero_duration_interception_quote():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, _, aid = setup(operator, attacker, defender, enabled=False)
        with sessions() as db:
            args = context(db, wid, cid, aid)
            before = counters(db, wid, aid)
            assert quoted_plan(db, *args).duration_us > 0
            with pytest.raises(HTTPException) as denied:
                quoted_plan(db, *args, patrol_seconds=0)
            assert denied.value.status_code == 409 and denied.value.detail == 'interception_not_active'
            assert counters(db, wid, aid) == before


def test_actual_army_cannot_quote_more_patrol_provisions_than_its_cargo_capacity():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, _, aid = setup(operator, attacker, defender, maximum=86400)
        with sessions() as db:
            args = context(db, wid, cid, aid)
            before = counters(db, wid, aid)
            with pytest.raises(HTTPException) as denied:
                quoted_plan(db, *args, patrol_seconds=86400)
            assert denied.value.status_code == 409 and denied.value.detail == 'mission_cargo_capacity'
            with pytest.raises(ValueError, match='cannot be combined'):
                quoted_plan(db, *args, meeting_us=args[-1]+1000000, patrol_seconds=60)
            assert counters(db, wid, aid) == before
