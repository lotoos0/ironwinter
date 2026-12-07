"""Actual PostgreSQL revision mismatches roll back after each readiness probe."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database import database, sessions
from app.main import app


@pytest.mark.parametrize('revisions', [[], ['0030'], ['9999'], ['0032', 'unexpected']])
def test_readiness_rejects_empty_stale_future_or_extra_database_heads(monkeypatch, revisions):
    with sessions() as db:
        transaction = db.begin()
        monkeypatch.setitem(app.dependency_overrides, database, lambda: db)
        try:
            db.execute(text('DELETE FROM alembic_version'))
            for revision in revisions:
                db.execute(text('INSERT INTO alembic_version (version_num) VALUES (:revision)'), {'revision': revision})
            with TestClient(app) as client:
                response = client.get('/api/v1/health/ready')
                assert response.status_code == 503
                assert response.json() == {'detail': 'dependencies_unavailable'}
                assert client.get('/api/v1/health/live').json() == {'status': 'ok'}
        finally:
            transaction.rollback()


def test_readiness_requires_migration_table_and_recovers_after_rollback(monkeypatch):
    with sessions() as db:
        transaction = db.begin()
        monkeypatch.setitem(app.dependency_overrides, database, lambda: db)
        try:
            db.execute(text('ALTER TABLE alembic_version RENAME TO readiness_test_versions'))
            with TestClient(app) as client:
                assert client.get('/api/v1/health/ready').status_code == 503
        finally:
            transaction.rollback()
        with TestClient(app) as client:
            assert client.get('/api/v1/health/ready').json() == {'status': 'ready'}
