"""Real city work and PostgreSQL rail reservation/commissioning; inactive test snapshot."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.cities.models import Balance, City, Ledger, Plot
from app.content import Catalog, load_catalog
from app.database import sessions
from app.economy.kernel import replan_city, settle_economy_timeline, settle_timeline
from app.economy.persistence import load_state
from app.logistics import work
from app.logistics.models import RailTrack, RailWorkEdge
from app.exploration.models import CityPosition
from app.simulation.models import Job
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from app.worker import process_world
from tests.test_city import admin_command, command, player
from tests.test_market_api import tick


def catalog():
    data = load_catalog('market-1').model_dump(exclude_unset=True)
    data['version'] = 'isolated-rail-work-test'
    data['buildings']['railway_station'] = {'cost': {'steel': 30, 'components': 2}, 'seconds': 60,
        'max_level': 20, 'workforce': 4, 'requires': {'command_center': 1}, 'unique': True,
        'economy': {'sector': 'civic', 'power_demand': 2, 'cold_floor_permille': 1000}}
    data['rail'] = {'algorithm': 'rail-1', 'facility': 'railway_station', 'edge_cost': {'steel': 10, 'components': 1},
        'edge_seconds': 600, 'minimum_condition': 500, 'maximum_edges': 64, 'maximum_order_edges': 8,
        'repair_percent': 25}
    return Catalog.model_validate(data)


def setup(client):
    with patch('app.worlds.service.load_catalog', return_value=catalog()):
        response = admin_command(client, '/worlds', {'name': 'Isolated rail work', 'mode': 'development',
            'ruleset': 'market-1', 'reason': 'Explicit inactive rail work test snapshot'})
    assert response.status_code == 201, response.text
    wid = UUID(response.json()['world_id'])
    with sessions.begin() as db:
        clock = db.get(WorldClock, wid)
        clock.game_us, clock.paused = 0, True
    assert command(client, f'/{wid}/join', {'city_name': 'Rail Owner', 'faction': 'foundry'}).status_code == 200
    built = command(client, f'/{wid}/city/construction', {'plot': 2, 'building': 'railway_station'})
    assert built.status_code == 200, built.text
    tick(wid, 1200)
    with sessions() as db:
        city = db.scalar(select(City).where(City.world_id == wid))
        home = db.get(CityPosition, (wid, city.id))
        dx = 1 if home.x < 128 else -1
        return wid, city.id, ((home.x, home.y), (home.x + dx, home.y), (home.x + 2 * dx, home.y))


def context(db, wid, cid):
    world = db.scalar(select(World).where(World.id == wid).with_for_update())
    city, rules, at = db.get(City, cid), world_catalog(db, world), db.get(WorldClock, wid).game_us
    settle_timeline(db, world, city, rules, at)
    return world, city, rules, at


def start(wid, cid, points, *, fail=False):
    with sessions.begin() as db:
        world, city, rules, at = context(db, wid, cid)
        job = work.start_build(db, world, city, rules, 2, uuid4(), points, at)
        if fail:
            raise RuntimeError('Injected reservation rollback')
        return job.id


def test_rail_replan_refreshes_wake_with_one_load_and_matches_fresh_checkpoint():
    with player(admin=True) as client:
        wid, cid, points = setup(client)
        jid = start(wid, cid, points)
        with sessions.begin() as db:
            world, city, rules, at = context(db, wid, cid)
            job = db.get_one(Job, jid)
            expected_due = job.due_us
            job.due_us = at + 1
            with patch('app.economy.kernel.load_state', wraps=load_state) as loads:
                state = replan_city(db, world, city, rules)
                assert loads.call_count == 1
            assert job.due_us == expected_due > at + 1
        with sessions() as db:
            world = db.get_one(World, wid)
            assert state == load_state(db, world, db.get_one(City, cid), world_catalog(db, world))
            assert db.get_one(Job, jid).due_us == expected_due


def test_paid_concurrent_track_reservation_exact_completion_repair_and_no_station_upgrade():
    with player(admin=True) as client:
        wid, cid, points = setup(client)
        def reserve():
            try:
                return start(wid, cid, points)
            except HTTPException as error:
                return error.detail
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: reserve(), range(2)))
        assert sum(isinstance(value, UUID) for value in results) == 1 and 'rail_station_busy' in results
        jid = next(value for value in results if isinstance(value, UUID))
        with sessions() as db:
            tracks = list(db.scalars(select(RailTrack).where(RailTrack.world_id == wid)))
            assert len(tracks) == 2 and all(t.condition == 0 and t.commissioned_us is None for t in tracks)
            assert db.scalar(select(func.sum(Ledger.delta)).where(Ledger.correlation_id == jid,
                Ledger.resource == 'steel')) == -20000
        tick(wid, 1800)
        with sessions.begin() as db:
            world, city, rules, at = context(db, wid, cid)
            tracks = list(db.scalars(select(RailTrack).where(RailTrack.world_id == wid)))
            job = db.get(Job, jid)
            assert job.status == 'completed' and all(t.commissioned_us == job.due_us for t in tracks)
            assert all(t.condition == 1000 and t.job_id is None for t in tracks)
            recorded = list(db.scalars(select(RailWorkEdge).where(RailWorkEdge.job_id == jid)))
            assert {r.track_id for r in recorded} == {t.id for t in tracks}
            assert len(recorded) == 2 and all(r.snapshot_status == 'recorded' and r.condition_before == 0 for r in recorded)
            assert db.get(Plot, (wid, cid, 2)).level == 1
            damaged = tracks[0]
            damaged.condition = 400  # Isolated damage boundary, not a player damage endpoint.
            db.flush()
            repair = work.start_repair(db, world, city, rules, 2, uuid4(), (damaged.id,), at)
            repair_id, track_id = repair.id, damaged.id
            assert repair.cost == {'steel': 1500, 'components': 150}
        tick(wid, 1200)
        with sessions() as db:
            assert db.get(Job, repair_id).status == 'completed'
            assert db.get(RailTrack, track_id).condition == 1000
            assert db.get(Plot, (wid, cid, 2)).level == 1
            repaired = db.scalar(select(RailWorkEdge).where(RailWorkEdge.job_id == repair_id))
            assert repaired.track_id == track_id and repaired.condition_before == 400


def test_reservation_and_completion_rollback_cancelled_edges_release_and_refund_once():
    with player(admin=True) as client:
        wid, cid, points = setup(client)
        with sessions() as db:
            before = db.get(Balance, (wid, cid, 'steel')).amount
        with pytest.raises(RuntimeError, match='reservation rollback'):
            start(wid, cid, points, fail=True)
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(RailTrack).where(RailTrack.world_id == wid)) == 0
            assert db.get(Balance, (wid, cid, 'steel')).amount == before
            assert db.scalar(select(func.count()).select_from(RailWorkEdge).where(RailWorkEdge.world_id == wid)) == 0
        jid = start(wid, cid, points)
        cancelled = command(client, f'/{wid}/jobs/{jid}/cancel', {})
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()['result']['refund'] == {'steel': 15000, 'components': 1500}
        assert command(client, f'/{wid}/jobs/{jid}/cancel', {}).status_code == 409
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(RailTrack).where(RailTrack.world_id == wid)) == 0
            rows = list(db.scalars(select(RailWorkEdge).where(RailWorkEdge.job_id == jid)))
            assert len(rows) == 2 and all(r.track_id is not None and r.condition_before == 0 for r in rows)
        jid = start(wid, cid, points)
        actual_complete = work.complete
        def fail_complete(*args):
            actual_complete(*args)
            args[0].flush()
            raise RuntimeError('Injected commissioning rollback')
        with patch('app.logistics.work.complete', side_effect=fail_complete), pytest.raises(RuntimeError, match='commissioning rollback'):
            tick(wid, 1800)
        with sessions() as db:
            assert db.get(Job, jid).status == 'active'
            assert all(t.commissioned_us is None and t.condition == 0 for t in
                db.scalars(select(RailTrack).where(RailTrack.world_id == wid)))
        for _ in range(16):
            process_world(wid)
        with sessions() as db:
            assert db.get(Job, jid).status == 'completed'
            assert all(t.condition == 1000 for t in db.scalars(select(RailTrack).where(RailTrack.world_id == wid)))


def test_workforce_pause_exact_resume_and_sql_geometry_owner_constraints():
    with player(admin=True) as client:
        wid, cid, points = setup(client)
        jid = start(wid, cid, points)
        with sessions.begin() as db:
            world, city, rules, _ = context(db, wid, cid)
            city.population = 10
            city.workforce = 6
            replan_city(db, world, city, rules)
        tick(wid, 600)
        with sessions.begin() as db:
            world, city, rules, at = context(db, wid, cid)
            # The periodic worker need not wake before the original due time;
            # a real settled command/read projection must still observe the pause.
            settle_economy_timeline(db, world, city, rules, at)
            job = db.get(Job, jid)
            assert job.status == 'active' and job.remaining_work_us == 1200 * 1000000
            assert job.paused_reason == 'workforce'
            city.population = 100
            city.workforce = 60
            replan_city(db, world, city, rules)
        tick(wid, 1800)
        with sessions() as db:
            assert db.get(Job, jid).status == 'completed'
            row = db.scalar(select(RailTrack).where(RailTrack.world_id == wid))
            rid = row.id
        for field, value in [('b_x', -1), ('account_id', uuid4())]:
            with pytest.raises(IntegrityError), sessions.begin() as db:
                row = db.get(RailTrack, rid)
                setattr(row, field, value)
                db.flush()


def test_broken_station_can_be_repaired_while_rail_pauses_and_cancelled_track_repair_keeps_damage():
    with player(admin=True) as client:
        wid, cid, points = setup(client)
        jid = start(wid, cid, points)
        with sessions.begin() as db:
            world, city, rules, _ = context(db, wid, cid)
            db.get(Plot, (wid, cid, 2)).condition = 0  # Explicit station damage fixture.
            replan_city(db, world, city, rules)
        tick(wid, 600)
        with sessions.begin() as db:
            world, city, rules, at = context(db, wid, cid)
            settle_economy_timeline(db, world, city, rules, at)
            assert db.get(Job, jid).paused_reason == 'facility'
            assert db.get(Job, jid).remaining_work_us == 1200 * 1000000
        repaired = command(client, f'/{wid}/city/repair', {'plot': 2, 'expected_condition': 0})
        assert repaired.status_code == 200, repaired.text
        tick(wid, 2400)
        with sessions.begin() as db:
            world, city, rules, at = context(db, wid, cid)
            assert db.get(Job, jid).status == 'completed'
            row = db.scalar(select(RailTrack).where(RailTrack.world_id == wid))
            row.condition = 400
            db.flush()
            repair = work.start_repair(db, world, city, rules, 2, uuid4(), (row.id,), at)
            rid, repair_id = row.id, repair.id
        cancelled = command(client, f'/{wid}/jobs/{repair_id}/cancel', {})
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()['result']['refund'] == {'steel': 1125, 'components': 112}
        tick(wid, 1200)
        with sessions() as db:
            row = db.get(RailTrack, rid)
            assert row.condition == 400 and row.job_id is None and row.commissioned_us is not None
            recorded = db.scalar(select(RailWorkEdge).where(RailWorkEdge.job_id == repair_id))
            assert recorded.track_id == rid and recorded.condition_before == 400


def test_immutable_history_detects_valid_sql_geometry_substitution_and_rejects_rewrites():
    with player(admin=True) as client:
        wid, cid, points = setup(client)
        jid = start(wid, cid, points)
        with sessions.begin() as db:
            row = db.scalar(select(RailWorkEdge).where(RailWorkEdge.job_id == jid).order_by(RailWorkEdge.ordinal))
            original = (row.a_x, row.a_y, row.b_x, row.b_y)
            rid = row.track_id
            track = db.get(RailTrack, rid)
            track.a_x, track.a_y, track.b_x, track.b_y = 0, 0, 0, 1
        with pytest.raises(RuntimeError, match='immutable edge snapshot'):
            tick(wid, 1800)
        with sessions.begin() as db:
            assert db.get(Job, jid).status == 'active'
            assert all(t.commissioned_us is None for t in db.scalars(select(RailTrack).where(RailTrack.world_id == wid)))
            track = db.get(RailTrack, rid)
            track.a_x, track.a_y, track.b_x, track.b_y = original
        for _ in range(16):
            process_world(wid)
        for operation in ['update', 'delete', 'append']:
            with pytest.raises(DBAPIError), sessions.begin() as db:
                row = db.get(RailWorkEdge, (wid, jid, 0))
                if operation == 'update':
                    row.condition_before = 500
                elif operation == 'delete':
                    db.delete(row)
                else:
                    db.add(RailWorkEdge(world_id=wid, job_id=jid, ordinal=2, city_id=cid,
                        account_id=row.account_id, catalog_id=row.catalog_id, job_kind='rail',
                        snapshot_status='recorded', track_id=uuid4(), a_x=0, a_y=0, b_x=0, b_y=1,
                        condition_before=0))
                db.flush()
        with sessions() as db:
            assert db.get(Job, jid).status == 'completed'
            rows = list(db.scalars(select(RailWorkEdge).where(RailWorkEdge.job_id == jid)))
            assert len(rows) == 2 and all(r.condition_before == 0 for r in rows)
