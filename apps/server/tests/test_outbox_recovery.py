import json
from unittest.mock import patch
from uuid import UUID

from redis.exceptions import ConnectionError
from sqlalchemy import select

from app.database import sessions
from app.security import cache
from app.simulation.models import Outbox
from app.worker import publish_outbox
from app.worlds.models import WorldClock
from tests.test_city import admin_command, command, player


def test_outbox_retries_after_redis_failure_without_reapplying_construction():
    with player(admin=True) as operator:
        made = admin_command(operator, '/worlds', dict(name='Outbox recovery', mode='development',
                             manual_clock=True, reason='Verify durable notification recovery'))
        assert made.status_code == 201, made.text
        wid = UUID(made.json()['world_id'])
        assert command(operator, f'/{wid}/join', dict(city_name='Recovery Hearth', faction='foundry')).status_code == 200
        assert command(operator, f'/{wid}/city/construction', dict(plot=2, building='coal_mine')).status_code == 200
        advanced = admin_command(operator, f'/worlds/{wid}/advance', dict(
            seconds=600, reason='Finish paid construction before publication'))
        assert advanced.status_code == 200, advanced.text

        def messages():
            with sessions() as db:
                return list(db.scalars(select(Outbox).where(Outbox.world_id == wid).order_by(Outbox.id)))

        before = messages()
        assert len(before) >= 2 and not any(row.published for row in before)
        assert sum(row.kind == 'construction_completed' for row in before) == 1
        account = before[0].account_id
        topic = f'world:{wid}:account:{account}'
        publish = cache.publish
        calls = 0

        def fail_second(channel, data):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ConnectionError('Simulated Redis interruption')
            return publish(channel, data)

        with cache.pubsub() as listener:
            listener.subscribe(topic)
            assert listener.get_message(timeout=5)['type'] == 'subscribe'
            with patch('app.worker.cache.publish', side_effect=fail_second):
                assert not publish_outbox(wid)
            assert not any(row.published for row in messages())
            assert publish_outbox(wid)
            frames = [json.loads(listener.get_message(timeout=5)['data']) for _ in range(len(before) + 1)]
            assert [frame['id'] for frame in frames] == [str(before[0].id), *[str(row.id) for row in before]]
            assert publish_outbox(wid)
            assert listener.get_message(timeout=0.1) is None
        assert all(row.published for row in messages())
        with sessions() as db:
            assert db.get_one(WorldClock, wid).revision == advanced.json()['clock']['revision']
        city = operator.get(f'/api/v1/worlds/{wid}/city').json()
        assert city['plots'][2]['level'] == 1
