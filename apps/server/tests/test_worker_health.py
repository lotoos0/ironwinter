from unittest.mock import patch
from uuid import uuid4

from app.security import cache
from app.worker_health import record_worker_progress
from tests.test_city import player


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
