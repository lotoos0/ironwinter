from threading import Event
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import select

from app import worker
from app.database import sessions
from app.security import cache
from app.worker_health import record_worker_progress
from app.worker import process_world
from app.worlds.models import World, WorldClock
from tests.test_city import admin_command, command, player


def test_worker_revisits_short_pages_and_rotates_bounded_retries_after_free_worlds():
    worlds = [uuid4() for _ in range(5)]
    stop = Event()
    with patch.object(worker, "stop", stop), patch.object(stop, "wait") as wait, \
            patch.object(worker, "sessions"), patch.object(worker.signal, "signal"), \
            patch.object(worker, "purge"), patch.object(worker, "publish_outbox", return_value=True), \
            patch.object(worker, "record_worker_progress"), \
            patch.object(worker, "world_batch", return_value=worlds) as batch, \
            patch.object(worker, "process_world") as process:
        process.side_effect = lambda world_id, **kwargs: world_id == worlds[-1]
        def finish_after_second_poll(_timeout: int) -> bool:
            if wait.call_count == 2:
                stop.set()
            return stop.is_set()

        wait.side_effect = finish_after_second_poll
        worker.main()
    assert [call.args[1] for call in batch.call_args_list] == [None, None]
    visits = [(call.args[0], call.kwargs.get("wait_for_lock", False)) for call in process.call_args_list]
    first_pass = [(world_id, False) for world_id in worlds]
    assert visits == (first_pass + [(worlds[0], True), (worlds[1], True)]
                      + first_pass + [(worlds[2], True), (worlds[3], True)])


def test_worker_heartbeat_distinguishes_fresh_stale_and_missing_progress():
    url = '/api/v1/admin/worker-health'
    key = f'test:worker-health:{uuid4()}'
    with player(admin=True) as operator, player() as citizen, \
            patch('app.worker_health.HEARTBEAT_KEY', key), patch('app.worker_health.time', return_value=1000) as now:
        assert citizen.get(url).status_code == 403
        assert operator.get(url).json() == {'status': 'unknown', 'age_seconds': None}
        try:
            record_worker_progress()
            assert 0 < cache.ttl(key) <= 600
            now.return_value = 1119
            assert operator.get(url).json() == {'status': 'running', 'age_seconds': 119}
            now.return_value = 1120
            assert operator.get(url).json() == {'status': 'stale', 'age_seconds': 120}
            assert operator.get('/api/v1/health/ready').status_code == 200
        finally:
            cache.delete(key)


def test_world_event_lag_reports_oldest_wake_and_clears_after_settlement():
    with player(admin=True) as operator, player() as citizen:
        created = admin_command(operator, '/worlds', dict(name='Lag measurement', mode='development',
            speed=5, manual_clock=True, reason='Measure a controlled worker backlog'))
        assert created.status_code == 201, created.text
        wid = UUID(created.json()['world_id'])
        url = f'/api/v1/admin/worlds/{wid}/event-lag'
        assert citizen.get(url).status_code == 403
        assert operator.get(url).json() == dict(next_due_us=None, lag_us=0, speed=5)
        assert command(operator, f'/{wid}/join', dict(city_name='Lag Hearth', faction='foundry')).status_code == 200
        assert command(operator, f'/{wid}/city/construction', dict(plot=2, building='coal_mine')).status_code == 200
        due = operator.get(url).json()['next_due_us']
        assert due > 0
        # Set the test clock without the GM advance command's immediate catch-up.
        with sessions.begin() as db:
            db.get_one(WorldClock, wid).game_us = due + 5_000_000
        assert operator.get(url).json() == dict(next_due_us=due, lag_us=5_000_000, speed=5)
        with sessions.begin() as db:
            db.scalar(select(World).where(World.id == wid).with_for_update())
            assert process_world(wid) is False
            assert process_world(wid, wait_for_lock=True) is False
            assert operator.get(url).json() == dict(next_due_us=due, lag_us=5_000_000, speed=5)
        assert process_world(wid, wait_for_lock=True) is True
        assert operator.get(url).json() == dict(next_due_us=None, lag_us=0, speed=5)
