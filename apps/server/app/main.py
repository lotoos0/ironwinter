import secrets
from asyncio import Semaphore
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from alembic.script import ScriptDirectory
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from redis.exceptions import RedisError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.models import Account, LoginSession
from app.security import DB, cache, current_session, digest, origin, rate_limit, secure
from app.worlds.routes import router as worlds_router
from app.admin.routes import router as admin_router
from app.military.routes import router as military_router
from app.combat.routes import router as combat_router
from app.exploration.routes import router as exploration_router
from app.research.routes import router as research_router
from app.commanders.routes import router as commanders_router
from app.market.routes import router as market_router
from app.logistics.routes import router as logistics_router
from app.diplomacy.routes import router as diplomacy_router
from app.diplomacy.attack_routes import router as attack_router
from app.diplomacy.interception_routes import router as interception_router
from app.diplomacy.reinforcement_routes import router as reinforcement_router
from app.diplomacy.escort_routes import router as escort_router
from app.communication.routes import admin_router as chat_admin_router
from app.communication.routes import router as chat_router
from app.diplomacy.alliance_routes import router as alliance_router

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[dict[str, Semaphore]]:
    # The API container has one CPU. Leave connections available for commands
    # while the two most expensive polling routes are busy.
    # Per process, below the 5 + 10 connection ceiling. Sync handlers need
    # free threads after authentication to finish and release their sessions.
    yield {"projection_slots": Semaphore(2), "database_slots": Semaphore(8)}


app = FastAPI(title="IRONWINTER", version="0.1.0", lifespan=lifespan)
app.include_router(worlds_router)
app.include_router(admin_router)
app.include_router(military_router)
app.include_router(combat_router)
app.include_router(exploration_router)
app.include_router(research_router)
app.include_router(commanders_router)
app.include_router(market_router)
app.include_router(logistics_router)
app.include_router(diplomacy_router)
app.include_router(attack_router)
app.include_router(interception_router)
app.include_router(reinforcement_router)
app.include_router(escort_router)
app.include_router(alliance_router)
app.include_router(chat_router)
app.include_router(chat_admin_router)
hasher = PasswordHasher()
dummy_hash = hasher.hash(secrets.token_urlsafe(32))
# Derive the expected revision from this image, never a manually copied number
# or whichever older migrator happened to run most recently.
schema_heads = frozenset(ScriptDirectory(str(Path(__file__).resolve().parents[1] / 'migrations')).get_heads())
if not schema_heads:
    raise RuntimeError('Application image has no migration head')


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


@app.get("/api/v1/health/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/health/ready")
def ready(db: DB) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
        if frozenset(db.scalars(text('SELECT version_num FROM alembic_version'))) != schema_heads:
            raise HTTPException(503, 'dependencies_unavailable')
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
    token = secrets.token_urlsafe(32)
    csrf = digest("csrf:" + token)
    db.add(LoginSession(token_hash=digest(token), csrf_hash=digest(csrf),
                        account_id=account.id, expires_at=datetime.now(UTC) + timedelta(days=7)))
    db.commit()
    response.set_cookie("iw_session", token, httponly=True, secure=secure,
                        samesite="strict", max_age=604800, path="/api")
    return {"email": account.email, "csrf": csrf, "role": "admin" if account.is_admin else "player"}


@app.get("/api/v1/auth/session")
def session_info(request: Request, db: DB) -> dict[str, str]:
    session = current_session(request, db)
    account = db.get(Account, session.account_id)
    assert account is not None
    # Stable for the lifetime of this opaque session: concurrent tabs/resumption
    # must not invalidate each other's commands. Login rotates both secrets.
    csrf = digest("csrf:" + request.cookies["iw_session"])
    if session.csrf_hash != digest(csrf):
        # Upgrade pre-M1 sessions once without revoking an existing login.
        session.csrf_hash = digest(csrf)
        db.commit()
    return {"email": account.email, "csrf": csrf, "role": "admin" if account.is_admin else "player"}


@app.post("/api/v1/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: DB) -> None:
    session = current_session(request, db)
    if not secrets.compare_digest(session.csrf_hash, digest(request.headers.get("x-csrf-token", ""))):
        raise HTTPException(403, "csrf_rejected")
    db.delete(session)
    db.commit()
    response.delete_cookie("iw_session", path="/api", secure=secure, httponly=True,
                           samesite="strict")
