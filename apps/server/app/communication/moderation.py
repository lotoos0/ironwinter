from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.admin.service import AdminCommand, audit, require_admin
from app.cities.models import City
from app.cities.service import world_clock
from app.communication.models import ChatReport, ChatSilence, Message
from app.communication.service import RETENTION, check
from app.worlds.models import World
from app.worlds.schemas import CommandResult
from app.worlds.service import clock_view, visible_world


class Review(AdminCommand):
    message_id: UUID
    decision: Literal['dismiss', 'hide', 'silence_24h']


class Case(BaseModel):
    message_id: UUID
    sender_name: str
    channel: str
    sent_at: datetime
    body: str
    category: str


class ReportWorld(BaseModel):
    world_id: UUID
    name: str
    pending: int


def pending_worlds(db: Session, actor: UUID, offset: int) -> list[ReportWorld]:
    require_admin(db, actor)
    if db.scalar(select(func.to_regclass('chat_reports'))) is None:
        return []
    rows = db.execute(select(World.id, World.name, func.count()).select_from(World)
        .join(ChatReport, ChatReport.world_id == World.id)
        .join(Message, (Message.world_id == World.id) & (Message.id == ChatReport.message_id))
        .where(~ChatReport.resolved, Message.sent_at > datetime.now(UTC) - RETENTION)
        .group_by(World.id, World.name).order_by(func.min(ChatReport.created_at), World.id)
        .offset(offset).limit(25))
    return [ReportWorld(world_id=wid, name=name, pending=count) for wid, name, count in rows]


def queue(db: Session, wid: UUID, actor: UUID) -> list[Case]:
    require_admin(db, actor)
    world = visible_world(db, wid, actor, lock=False)
    check(db, world)
    rows = db.execute(select(Message, ChatReport.category, City.name).select_from(Message)
        .join(ChatReport, (ChatReport.world_id == Message.world_id) & (ChatReport.message_id == Message.id))
        .join(City, City.id == Message.sender_id).where(Message.world_id == wid,
            Message.sent_at > datetime.now(UTC) - RETENTION, ~ChatReport.resolved)
        .order_by(ChatReport.created_at, Message.id).limit(50))
    return [Case(message_id=m.id, sender_name=name, channel=m.channel, sent_at=m.sent_at,
                 body=m.body, category=category) for m, category, name in rows]


def review(db: Session, world: World, actor: UUID, body: Review) -> CommandResult:
    require_admin(db, actor)
    check(db, world)
    now = datetime.now(UTC)
    message = db.get(Message, (world.id, body.message_id))
    if not message or message.sent_at <= now - RETENTION or not db.scalar(select(ChatReport.reporter_id).where(
            ChatReport.world_id == world.id, ChatReport.message_id == body.message_id, ~ChatReport.resolved).limit(1)):
        raise HTTPException(404, 'chat_message_unavailable')
    if body.decision != 'dismiss':
        message.hidden = True
    if body.decision == 'silence_24h':
        db.merge(ChatSilence(world_id=world.id, city_id=message.sender_id, until=now + timedelta(hours=24)))
    db.execute(update(ChatReport).where(ChatReport.world_id == world.id,
        ChatReport.message_id == message.id, ~ChatReport.resolved).values(resolved=True))
    audit(db, actor, world.id, 'chat_' + body.decision, body.reason,
          {'message_id': str(message.id), 'city_id': str(message.sender_id)})
    return CommandResult(world_id=world.id, clock=clock_view(world_clock(db, world), now), result={})
