"""Receive-only chat invalidations. Only REST returns message data."""
import asyncio
import logging
import os
from contextlib import suppress
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.cities.service import own_city
from app.communication.models import Message
from app.communication.service import Channel, affiliation, check, visible
from app.database import sessions
from app.models import LoginSession
from app.security import cache, digest, origin, rate_limit
from app.worlds.models import World
from app.worlds.service import visible_world

HEARTBEAT = 15.0


def topic(wid: UUID, channel: str, scope: UUID | int | None) -> str:
    return f'chat:{wid}:{channel}:{scope}'


def destinations(db: Session, wid: UUID, mid: UUID) -> set[str]:
    message = db.get_one(Message, (wid, mid))
    if message.recipient_id:
        return {topic(wid, 'private', cid) for cid in (message.sender_id, message.recipient_id)}
    return {topic(wid, message.channel, message.alliance_id or message.region)}


def publish(topics: set[str]) -> None:
    try:
        for name in topics:
            cache.publish(name, 'refresh')
    except RedisError:
        # The command already committed. Heartbeat reconciliation repairs missed wakes.
        logging.warning('Chat update deferred to reconciliation')


def snapshot(token: str, wid: UUID, channel: Channel, catalog_id: str | None = None) -> tuple[str, str, list[UUID]]:
    with sessions() as db:
        login = db.get(LoginSession, token)
        if not login or login.expires_at <= datetime.now(UTC):
            raise HTTPException(401)
        if catalog_id is None:
            rate_limit(str(login.account_id), namespace='chat-connect', limit=30)
        db.execute(select(World.id).where(World.id == wid).with_for_update(read=True))
        world = visible_world(db, wid, login.account_id, lock=False)
        if catalog_id != world.catalog_id:
            check(db, world)
        city = own_city(db, wid, login.account_id)
        scope: UUID | int | None = None
        if channel == 'regional':
            scope = city.region
        elif channel == 'private':
            scope = city.id
        elif channel == 'alliance':
            scope = affiliation(db, city)
            if not scope:
                raise HTTPException(403)
        query = visible(db, city, datetime.now(UTC)).with_only_columns(Message.id).where(
            Message.channel == channel).order_by(Message.sent_at.desc(), Message.id.desc()).limit(25)
        return world.catalog_id, topic(wid, channel, scope), list(db.scalars(query))


async def stream(socket: WebSocket, world_id: UUID, channel: Channel) -> None:
    cookie = socket.cookies.get('iw_session')
    if not cookie or socket.headers.get('origin') != origin:
        await socket.close(code=1008)
        return
    token = digest(cookie)
    try:
        catalog, name, _ = await asyncio.to_thread(snapshot, token, world_id, channel)
        async with Redis.from_url(os.environ['REDIS_URL'], socket_connect_timeout=2) as redis:
            async with redis.pubsub() as pub:
                await pub.subscribe(name)
                ack = await pub.get_message(timeout=3)
                if not ack or ack['type'] != 'subscribe':
                    raise RedisError('Subscription timed out')
                # Capture a baseline after subscribing so no commit falls into the handshake gap.
                catalog, current, previous = await asyncio.to_thread(snapshot, token, world_id, channel, catalog)
                if current != name:
                    raise HTTPException(403)
                await socket.accept()
                sequence = 0
                await socket.send_json({'type': 'sync', 'sequence': sequence})
                last_frame = asyncio.get_running_loop().time()
                incoming = asyncio.create_task(socket.receive())
                try:
                    while True:
                        wake = asyncio.create_task(pub.get_message(ignore_subscribe_messages=True, timeout=HEARTBEAT))
                        try:
                            await asyncio.wait((wake, incoming), return_when=asyncio.FIRST_COMPLETED)
                            if incoming.done():
                                if incoming.result()['type'] != 'websocket.disconnect':
                                    await socket.close(code=1008)
                                return
                            event = wake.result()
                        finally:
                            if not wake.done():
                                wake.cancel()
                                with suppress(asyncio.CancelledError):
                                    await wake
                        catalog, current, ids = await asyncio.to_thread(snapshot, token, world_id, channel, catalog)
                        if current != name:
                            raise HTTPException(403)
                        if ids != previous:
                            sequence += 1
                            previous = ids
                            await socket.send_json({'type': 'sync', 'sequence': sequence})
                            last_frame = asyncio.get_running_loop().time()
                        elif not event or asyncio.get_running_loop().time() - last_frame >= HEARTBEAT:
                            await socket.send_json({'type': 'heartbeat', 'sequence': sequence})
                            last_frame = asyncio.get_running_loop().time()
                        # Bound database checks and refreshes even when the
                        # subscriber cannot see messages on a busy topic.
                        if event:
                            await asyncio.sleep(1)
                finally:
                    incoming.cancel()
                    with suppress(asyncio.CancelledError):
                        await incoming
    except HTTPException as error:
        await socket.close(code=4401 if error.status_code == 401 else 4403)
    except (RedisError, SQLAlchemyError):
        await socket.close(code=1013)
    except (WebSocketDisconnect, OSError):
        return
