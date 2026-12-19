import os
from collections.abc import AsyncIterator, Iterator

from fastapi import Depends, Request
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
sessions = sessionmaker(engine, expire_on_commit=False)


async def projection_slot(request: Request) -> AsyncIterator[None]:
    # Wait before authentication opens the request's database transaction.
    slots = getattr(request.state, "projection_slots", None)
    if slots is None:  # ASGI clients without lifespan support
        yield
        return
    async with slots:
        yield


async def database_slot(request: Request) -> AsyncIterator[None]:
    # Queue before sync dependencies can occupy threads waiting for a connection.
    # Keep the permit until the session dependency has closed, including on errors.
    slots = getattr(request.state, "database_slots", None)
    if slots is None:
        yield
        return
    async with slots:
        yield


def database(_slot: None = Depends(database_slot)) -> Iterator[Session]:
    with sessions() as session:
        yield session
