"""Chat is ordered and retained in wall time, independent of simulation speed."""
from datetime import UTC, datetime, timedelta
from typing import Literal
from unicodedata import category, normalize
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Select, delete, func, or_, select, tuple_
from sqlalchemy.orm import Session, aliased

from app.cities.models import City
from app.cities.service import own_city, world_clock
from app.communication.models import ChatFilter, ChatReport, ChatSilence, Message
from app.diplomacy.alliance_models import Alliance, AllianceEvent, AllianceMember
from app.diplomacy.relations import known
from app.worlds.models import World
from app.worlds.schemas import CommandResult
from app.worlds.service import clock_view, world_catalog

Channel = Literal['global', 'regional', 'alliance', 'private']
RETENTION = timedelta(days=30)


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Send(Input):
    channel: Channel
    recipient_id: UUID | None = None
    alliance_id: UUID | None = None
    body: str = Field(min_length=1, max_length=500)

    @field_validator('body')
    @classmethod
    def clean(cls, text: str) -> str:
        value = normalize('NFC', text)
        if any(category(c) in ('Cc', 'Cf', 'Cs', 'Zp', 'Zl') for c in value) or len(value) > 500:
            raise ValueError('Use one printable line')
        return value


class Filter(Input):
    other_id: UUID
    mode: Literal['mute', 'block', 'clear']


class Report(Input):
    message_id: UUID
    category: Literal['spam', 'abuse', 'other']


class Entry(BaseModel):
    id: UUID
    sender_id: UUID
    sender_name: str
    recipient_id: UUID | None
    recipient_name: str | None
    body: str
    sent_at: datetime


class FilterView(BaseModel):
    other_id: UUID
    name: str
    mode: str


def check(db: Session, world: World) -> None:
    if world_catalog(db, world).alliance is None:
        raise HTTPException(409, 'chat_not_active')


def reader(db: Session, world: World, actor: UUID) -> City:
    db.execute(select(World.id).where(World.id == world.id).with_for_update(read=True))
    check(db, world)
    return own_city(db, world.id, actor)


def affiliation(db: Session, city: City) -> UUID | None:
    row = db.get(AllianceMember, (city.world_id, city.id))
    return row.alliance_id if row else None


def visible(db: Session, city: City, now: datetime, channel: Channel | None = None) -> Select[tuple[Message]]:
    m = Message
    ignored = select(ChatFilter.other_id).where(ChatFilter.world_id == city.world_id, ChatFilter.owner_id == city.id)
    query = select(m).where(m.world_id == city.world_id, m.sent_at > now - RETENTION, ~m.hidden,
                            m.sender_id.not_in(ignored))
    scopes = {
        'global': m.channel == 'global',
        'regional': (m.channel == 'regional') & (m.region == city.region),
        'private': (m.channel == 'private') & or_(m.sender_id == city.id, m.recipient_id == city.id),
    }
    if channel is not None and channel in scopes:
        return query.where(scopes[channel])
    aid = affiliation(db, city)
    floor = select(func.max(AllianceEvent.revision)).where(AllianceEvent.world_id == city.world_id,
        AllianceEvent.alliance_id == aid, AllianceEvent.actor_id == city.id,
        AllianceEvent.action.in_(['create', 'accept'])).scalar_subquery()
    scopes['alliance'] = (m.channel == 'alliance') & (m.alliance_id == aid) & (m.roster_revision >= floor)
    return query.where(scopes[channel] if channel is not None else or_(*scopes.values()))


def history(db: Session, world: World, actor: UUID, channel: Channel, before: UUID | None,
            limit: int) -> list[Entry]:
    city = reader(db, world, actor)
    if channel == 'alliance' and not affiliation(db, city):
        raise HTTPException(404, 'alliance_not_found')
    query = visible(db, city, datetime.now(UTC), channel)
    if before:
        anchor = db.scalar(query.where(Message.id == before))
        if not anchor:
            raise HTTPException(404, 'chat_message_unavailable')
        query = query.where(or_(Message.sent_at < anchor.sent_at,
            (Message.sent_at == anchor.sent_at) & (Message.id < anchor.id)))
    recipient = aliased(City)
    rows = db.execute(query.add_columns(City.name, recipient.name).join(City, City.id == Message.sender_id)
        .outerjoin(recipient, recipient.id == Message.recipient_id)
        .order_by(Message.sent_at.desc(), Message.id.desc()).limit(limit))
    return [Entry(id=m.id, sender_id=m.sender_id, sender_name=name, recipient_id=m.recipient_id,
        recipient_name=other, body=m.body, sent_at=m.sent_at) for m, name, other in rows]


def filters(db: Session, world: World, actor: UUID) -> list[FilterView]:
    city = reader(db, world, actor)
    return [FilterView(other_id=f.other_id, name=name, mode=f.mode) for f, name in db.execute(
        select(ChatFilter, City.name).join(City, City.id == ChatFilter.other_id).where(
            ChatFilter.world_id == world.id, ChatFilter.owner_id == city.id).order_by(City.name, City.id).limit(200))]


def contact(db: Session, world: World, city: City, other_id: UUID, now: datetime) -> None:
    other = db.get(City, other_id)
    if other and other.world_id == world.id and other.id != city.id:
        aid = affiliation(db, city)
        if (aid and affiliation(db, other) == aid) or known(db, world, city, other):
            return
        if db.scalar(visible(db, city, now).where(Message.sender_id == other_id).limit(1)):
            return
    raise HTTPException(404, 'chat_contact_unavailable')


def send(db: Session, world: World, city: City, body: Send, now: datetime) -> UUID:
    silence = db.get(ChatSilence, (world.id, city.id))
    if silence and silence.until > now:
        raise HTTPException(403, 'chat_silenced')
    if (body.channel == 'private') != bool(body.recipient_id) or (body.channel == 'alliance') != bool(body.alliance_id):
        raise HTTPException(422, 'chat_address_invalid')
    revision = None
    if body.alliance_id:
        if affiliation(db, city) != body.alliance_id:
            raise HTTPException(404, 'alliance_not_found')
        revision = db.get_one(Alliance, (world.id, body.alliance_id)).revision
    if body.recipient_id:
        contact(db, world, city, body.recipient_id, now)
        for owner, other in ((city.id, body.recipient_id), (body.recipient_id, city.id)):
            rule = db.get(ChatFilter, (world.id, owner, other))
            if rule and rule.mode == 'block':
                raise HTTPException(404, 'chat_contact_unavailable')
    identifier = uuid4()
    db.add(Message(world_id=world.id, id=identifier, sender_id=city.id, channel=body.channel,
        recipient_id=body.recipient_id, region=city.region if body.channel == 'regional' else None,
        alliance_id=body.alliance_id, roster_revision=revision, body=body.body, sent_at=now))
    return identifier


def apply(db: Session, world: World, actor: UUID, body: Send | Filter | Report) -> CommandResult:
    check(db, world)
    city = own_city(db, world.id, actor)
    now = datetime.now(UTC)
    result: dict[str, str] = {}
    if isinstance(body, Send):
        result['message_id'] = str(send(db, world, city, body, now))
    elif isinstance(body, Filter):
        prior = db.get(ChatFilter, (world.id, city.id, body.other_id))
        if prior:
            if body.mode == 'clear':
                db.delete(prior)
            else:
                prior.mode = body.mode
        elif body.mode != 'clear':
            contact(db, world, city, body.other_id, now)
            count = db.scalar(select(func.count()).select_from(ChatFilter).where(
                ChatFilter.world_id == world.id, ChatFilter.owner_id == city.id))
            if count and count >= 200:
                raise HTTPException(409, 'chat_filter_limit')
            db.add(ChatFilter(world_id=world.id, owner_id=city.id, other_id=body.other_id, mode=body.mode))
    else:
        message = db.scalar(visible(db, city, now).where(Message.id == body.message_id, Message.sender_id != city.id))
        if not message:
            raise HTTPException(404, 'chat_message_unavailable')
        if not db.get(ChatReport, (world.id, message.id, city.id)):
            db.add(ChatReport(world_id=world.id, reporter_id=city.id, message_id=message.id,
                              category=body.category, created_at=now))
    db.flush()
    return CommandResult(world_id=world.id, clock=clock_view(world_clock(db, world), now), result=result)


def purge(db: Session, now: datetime) -> None:
    # Let retained installations run their worker before the chat migration.
    if db.scalar(select(func.to_regclass('chat_messages'))) is not None:
        due = select(Message.world_id, Message.id).where(Message.sent_at <= now - RETENTION).order_by(
            Message.sent_at).limit(500).with_for_update(skip_locked=True)
        db.execute(delete(Message).where(tuple_(Message.world_id, Message.id).in_(due))
                   .execution_options(synchronize_session=False))
