import hashlib
import os
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import database
from app.models import Account, LoginSession

app = FastAPI(title="IRONWINTER", version="0.1.0")
DB = Annotated[Session, Depends(database)]
hasher = PasswordHasher()
dummy_hash = hasher.hash(secrets.token_urlsafe(32))
cache = Redis.from_url(os.environ["REDIS_URL"], socket_timeout=2, socket_connect_timeout=2)
origin = os.environ.get("APP_ORIGIN", "http://localhost:8080")
secure = os.environ.get("COOKIE_SECURE", "true").lower() == "true"


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@app.middleware("http")
async def boundaries(request: Request, call_next):  # type: ignore[no-untyped-def]
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        if request.headers.get("origin") != origin:
            return JSONResponse({"detail": "origin_rejected"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)


def rate_limit(email: str) -> None:
    key = "auth:" + digest(email)
    try:
        # Atomic increment and TTL assignment; no permanent keys after a process crash.
        count = cache.eval(
            "local n=redis.call('INCR',KEYS[1]); "
            "if n==1 then redis.call('EXPIRE',KEYS[1],60) end; return n", 1, key
        )
        if int(count) > 10:  # type: ignore[arg-type]
            raise HTTPException(429, "rate_limited")
    except RedisError as exc:
        raise HTTPException(503, "authentication_unavailable") from exc


def current_session(request: Request, db: DB) -> LoginSession:
    token = request.cookies.get("iw_session", "")
    session = db.get(LoginSession, digest(token)) if token else None
    if session is None or session.expires_at <= datetime.now(UTC):
        raise HTTPException(401, "authentication_required")
    return session


@app.get("/api/v1/health/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/health/ready")
def ready(db: DB) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
        db.execute(select(Account.id).limit(1))
        cache.ping()
    except (SQLAlchemyError, RedisError) as exc:
        raise HTTPException(503, "dependencies_unavailable") from exc
    return {"status": "ready"}


@app.post("/api/v1/auth/register", status_code=202)
def register(body: Credentials, db: DB) -> dict[str, str]:
    email = str(body.email).lower()
    rate_limit(email)
    account = Account(email=email, password_hash=hasher.hash(body.password),
                      created_at=datetime.now(UTC))
    db.add(account)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
    # Deliberately identical for an existing address.
    return {"status": "registration_received"}


@app.post("/api/v1/auth/login")
def login(body: Credentials, request: Request, response: Response, db: DB) -> dict[str, str]:
    email = str(body.email).lower()
    rate_limit(email)
    account = db.scalar(select(Account).where(Account.email == email))
    try:
        hasher.verify(account.password_hash if account else dummy_hash, body.password)
    except VerificationError as exc:
        raise HTTPException(401, "invalid_credentials") from exc
    if account is None:
        raise HTTPException(401, "invalid_credentials")
    previous = request.cookies.get("iw_session")
    if previous:
        old = db.get(LoginSession, digest(previous))
        if old:
            db.delete(old)
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    db.add(LoginSession(token_hash=digest(token), csrf_hash=digest(csrf),
                        account_id=account.id, expires_at=datetime.now(UTC) + timedelta(days=7)))
    db.commit()
    response.set_cookie("iw_session", token, httponly=True, secure=secure,
                        samesite="strict", max_age=604800, path="/api")
    return {"email": account.email, "csrf": csrf}


@app.get("/api/v1/auth/session")
def session_info(request: Request, db: DB) -> dict[str, str]:
    session = current_session(request, db)
    account = db.get(Account, session.account_id)
    assert account is not None
    # Rotate CSRF on resumption so the secret never needs a readable cookie.
    csrf = secrets.token_urlsafe(32)
    session.csrf_hash = digest(csrf)
    db.commit()
    return {"email": account.email, "csrf": csrf}


@app.post("/api/v1/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: DB) -> None:
    session = current_session(request, db)
    if not secrets.compare_digest(session.csrf_hash, digest(request.headers.get("x-csrf-token", ""))):
        raise HTTPException(403, "csrf_rejected")
    db.delete(session)
    db.commit()
    response.delete_cookie("iw_session", path="/api", secure=secure, httponly=True,
                           samesite="strict")
