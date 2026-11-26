"""Run against an explicitly configured, migrated PostgreSQL database and Redis."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database import sessions
from app.main import app, digest, origin
from app.models import Account, LoginSession


def test_health_and_origin_boundary() -> None:
    with TestClient(app) as client:
        assert client.get("/api/v1/health/live").status_code == 200
        assert client.get("/api/v1/health/ready").status_code == 200
        assert client.post("/api/v1/auth/login", json={}).status_code == 403
        assert client.get("/api/v1/auth/session").status_code == 401


def test_account_session_rotation_csrf_and_revocation() -> None:
    email = f"commander-{uuid4().hex}@example.com"
    body = {"email": email, "password": "local-integration-password"}
    with TestClient(app, base_url=origin, headers={"origin": origin}) as client:
        assert client.post("/api/v1/auth/register", json=body).status_code == 202
        assert client.post("/api/v1/auth/register", json=body).json() == {
            "status": "registration_received"}
        wrong = client.post("/api/v1/auth/login", json={**body, "password": "wrong-password-long"})
        assert wrong.status_code == 401
        login = client.post("/api/v1/auth/login", json=body)
        assert login.status_code == 200
        cookie = login.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        first_token = client.cookies["iw_session"]
        csrf = login.json()["csrf"]
        with sessions() as db:
            account = db.scalar(select(Account).where(Account.email == email))
            assert account and account.password_hash.startswith("$argon2id$")
            assert account.password_hash != body["password"]
            assert db.get(LoginSession, digest(first_token)) is not None
            assert db.get(LoginSession, first_token) is None
        assert client.post("/api/v1/auth/logout").status_code == 403
        assert client.get("/api/v1/auth/session").json()["email"] == email
        # Concurrent tabs/resumption preserve the current session CSRF secret.
        assert client.get("/api/v1/auth/session").json()["csrf"] == csrf
        assert client.post("/api/v1/auth/login", json=body).status_code == 200
        with sessions() as db:
            assert db.get(LoginSession, digest(first_token)) is None
        resumed = client.get("/api/v1/auth/session").json()
        assert client.post("/api/v1/auth/logout", headers={"x-csrf-token": resumed["csrf"]}).status_code == 204
        assert client.get("/api/v1/auth/session").status_code == 401


def test_expired_session_and_input_validation() -> None:
    email = f"expired-{uuid4().hex}@example.com"
    body = {"email": email, "password": "local-integration-password"}
    with TestClient(app, base_url=origin, headers={"origin": origin}) as client:
        assert client.post("/api/v1/auth/register", json={**body, "password": "short"}).status_code == 422
        assert client.post("/api/v1/auth/register", json=body).status_code == 202
        assert client.post("/api/v1/auth/login", json=body).status_code == 200
        with sessions.begin() as db:
            session = db.get(LoginSession, digest(client.cookies["iw_session"]))
            assert session
            session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        assert client.get("/api/v1/auth/session").status_code == 401


def test_concurrent_session_resumption_keeps_csrf_valid() -> None:
    body = {"email": f"tabs-{uuid4().hex}@example.com", "password": "multi-tab-integration-password"}
    with TestClient(app, base_url=origin, headers={"origin": origin}) as client:
        assert client.post("/api/v1/auth/register", json=body).status_code == 202
        response = client.post("/api/v1/auth/login", json=body)
        assert response.status_code == 200
        csrf, cookies = response.json()["csrf"], dict(client.cookies)

        def resume(_: int) -> str:
            with TestClient(app, base_url=origin, cookies=cookies) as tab:
                response = tab.get("/api/v1/auth/session")
                assert response.status_code == 200
                return str(response.json()["csrf"])

        with ThreadPoolExecutor(max_workers=4) as pool:
            assert list(pool.map(resume, range(4))) == [csrf] * 4
        assert client.post("/api/v1/auth/logout", headers={"x-csrf-token": csrf}).status_code == 204
