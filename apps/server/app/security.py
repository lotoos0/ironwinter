"""Shared authenticated boundaries for HTTP commands and reads."""
import hashlib
import os
import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.database import database
from app.models import LoginSession

DB = Annotated[Session, Depends(database)]
origin = os.environ.get("APP_ORIGIN", "http://localhost:8080")
secure = os.environ.get("COOKIE_SECURE", "true").lower() == "true"
cache = Redis.from_url(os.environ["REDIS_URL"], socket_timeout=2, socket_connect_timeout=2)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def rate_limit(subject: str, *, limit: int = 10, namespace: str = "auth") -> None:
    try:
        count = cache.eval(
            "local n=redis.call('INCR',KEYS[1]); "
            "if n==1 then redis.call('EXPIRE',KEYS[1],60) end; return n",
            1, namespace + ":" + digest(subject),
        )
        if int(count) > limit:  # type: ignore[arg-type]
            raise HTTPException(429, "rate_limited")
    except RedisError as exc:
        raise HTTPException(503, "authentication_unavailable") from exc


def current_session(request: Request, db: DB) -> LoginSession:
    token = request.cookies.get("iw_session", "")
    session = db.get(LoginSession, digest(token)) if token else None
    if session is None or session.expires_at <= datetime.now(UTC):
        raise HTTPException(401, "authentication_required")
    return session


def command_session(request: Request, db: DB) -> LoginSession:
    session = current_session(request, db)
    if not secrets.compare_digest(session.csrf_hash, digest(request.headers.get("x-csrf-token", ""))):
        raise HTTPException(403, "csrf_rejected")
    rate_limit(str(session.account_id), limit=120, namespace="command")
    return session
