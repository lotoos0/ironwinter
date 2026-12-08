"""Real native carriers/recalls; explicit observer-position boundary fixtures.

These are fog/SQL/timeline/privacy tests, not normal paid scouting acceptance.
"""
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.cities.models import City, Ledger
from app.database import sessions
from app.diplomacy.transit_sight import read
from app.economy.kernel import replan_city
from app.exploration.geography import region
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.service import observe
from app.military.models import Army, UnitStack, UnitLedger
from app.models import Account
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_market_shipments import setup, send, forward


def observer_at(observer, wid, point):
    with sessions.begin() as db:
        email = observer.get('/api/v1/auth/session').json()['email']
        actor = db.scalar(select(Account.id).where(Account.email == email))
        city = db.scalar(select(City).where(City.world_id == wid, City.account_id == actor))
        position = db.get(CityPosition, (wid, city.id))
        position.x, position.y = point
        city.region = region(point)
        return actor


def prepare(seller, buyer, observer):
    wid, sid, bid, aid, tid = setup(seller, buyer)
    joined = command(observer, f'/{wid}/join', {'city_name': 'Sight Observer', 'faction': 'foundry'})
    assert joined.status_code == 200, joined.text
    with sessions() as db:
        position = db.get(CityPosition, (wid, sid))
        point = position.x, position.y
    actor = observer_at(observer, wid, (point[0]+1, point[1]))
    return wid, sid, bid, aid, tid, actor, point


def sight(wid, actor, point, **kwargs):
    with sessions() as db:
        return read(db, wid, actor, x=max(0, point[0]-8), y=max(0, point[1]-8), **kwargs)


def test_native_visible_carrier_has_only_public_current_contact_and_no_writes():
    with player(admin=True) as seller, player(admin=True) as buyer, player(admin=True) as observer, player(admin=True) as outsider:
        wid, sid, bid, aid, tid, actor, point = prepare(seller, buyer, observer)
        mid = send(wid, sid, aid, tid)
        with sessions() as db:
            revision = db.get(WorldClock, wid).revision
            ledger_count = db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid))
            owner = db.get(City, sid).account_id
            email = outsider.get('/api/v1/auth/session').json()['email']
            stranger = db.scalar(select(Account.id).where(Account.email == email))
            assert stranger is not None
        result = sight(wid, actor, point)
        assert not result.catching_up and len(result.contacts) == 1
        contact = result.contacts[0]
        assert contact.mission_id == mid and contact.city_id == sid
        assert (contact.position.x, contact.position.y) == point
        assert set(contact.model_dump()) == {'mission_id', 'city_id', 'city_name', 'position', 'observed_us'}
        assert sight(wid, owner, point).contacts == []
        with sessions() as db:
            assert db.get(WorldClock, wid).revision == revision
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid)) == ledger_count
            with pytest.raises(HTTPException) as denied:
                read(db, wid, stranger)
            assert denied.value.status_code == 404 and denied.value.detail == 'membership_not_found'


def test_remembered_contact_and_overdue_movement_never_publish_stale_targets():
    with player(admin=True) as seller, player(admin=True) as buyer, player(admin=True) as observer:
        wid, sid, bid, aid, tid, actor, point = prepare(seller, buyer, observer)
        mid = send(wid, sid, aid, tid)
        assert len(sight(wid, actor, point).contacts) == 1
        with sessions.begin() as db:
            world = db.get(World, wid)
            observe(db, world, actor, {point}, db.get(WorldClock, wid).game_us)
        observer_at(observer, wid, (point[0]+64 if point[0]<128 else point[0]-64, point[1]))
        assert sight(wid, actor, point).contacts == []
        observer_at(observer, wid, (point[0]+1, point[1]))
        with sessions() as db:
            db.get(WorldClock, wid).game_us = db.get(Mission, mid).due_us
            db.flush()
            result = read(db, wid, actor, x=point[0]-1, y=point[1]-1)
            assert result.catching_up and result.contacts == []
            db.rollback()


def test_hidden_earlier_formation_is_filtered_before_sql_page_limit():
    with player(admin=True) as seller, player(admin=True) as buyer, player(admin=True) as observer:
        wid, sid, bid, aid, tid, actor, point = prepare(seller, buyer, observer)
        with sessions.begin() as db:
            city, world = db.get(City, bid), db.get(World, wid)
            hidden = Army(id=uuid4(), world_id=wid, city_id=bid, account_id=city.account_id,
                name='Explicit sight boundary army', kind='field', status='stationed')
            db.add(hidden)
            db.flush()
            db.add(UnitStack(world_id=wid, army_id=hidden.id, unit='frost_riflemen', count=1, wound_milli=0))
            db.add(UnitLedger(world_id=wid, army_id=hidden.id, unit='frost_riflemen', delta=1,
                reason='sight_boundary_fixture', correlation_id=uuid4(), game_us=db.get(WorldClock, wid).game_us))
            replan_city(db, world, city, world_catalog(db, world))
            position = db.get(CityPosition, (wid, bid))
            hidden_id, destination = hidden.id, (position.x+1, position.y)
        result = command(buyer, f'/{wid}/missions/scout', {'army_id': str(hidden_id), 'x': destination[0], 'y': destination[1]})
        assert result.status_code == 200, result.text
        with sessions() as db:
            at = db.get(WorldClock, wid).game_us
        forward(seller, wid, at+1000000)
        mid = send(wid, sid, aid, tid)
        page = sight(wid, actor, point, limit=1)
        assert [c.mission_id for c in page.contacts] == [mid]
        assert sight(wid, actor, point, limit=1, offset=1).contacts == []


def test_actual_recall_uses_return_plan_and_completed_carrier_disappears():
    with player(admin=True) as seller, player(admin=True) as buyer, player(admin=True) as observer:
        wid, sid, bid, aid, tid, actor, point = prepare(seller, buyer, observer)
        mid = send(wid, sid, aid, tid)
        with sessions() as db:
            next_us = db.get(Mission, mid).due_us
        forward(seller, wid, next_us)
        result = command(seller, f'/{wid}/missions/{mid}/recall', {})
        assert result.status_code == 200, result.text
        with sessions() as db:
            next_us = db.get(Mission, mid).due_us
        forward(seller, wid, next_us)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status == 'returning' and mission.return_plan
            plan = decode(mission)
            point = plan.points[mission.step]
            end = mission.recalled_us + plan.duration_us
        observer_at(observer, wid, (point[0]+1, point[1]))
        assert [c.mission_id for c in sight(wid, actor, point).contacts] == [mid]
        with sessions() as db:
            db.get(Mission, mid).plan_hash = '0'*64
            db.flush()
            with pytest.raises(RuntimeError, match='integrity'):
                read(db, wid, actor, x=max(0, point[0]-8), y=max(0, point[1]-8))
            db.rollback()
        forward(seller, wid, end)
        assert sight(wid, actor, point).contacts == []


def test_same_coordinate_carrier_in_another_world_cannot_enter_contacts():
    with player(admin=True) as seller, player(admin=True) as buyer, player(admin=True) as observer:
        wid, sid, bid, aid, tid, actor, point = prepare(seller, buyer, observer)
        mid = send(wid, sid, aid, tid)
        other, osid, _, oaid, otid = setup(seller, buyer)
        foreign_mid = send(other, osid, oaid, otid)
        with sessions() as db:
            position = db.get(CityPosition, (other, osid))
            assert (position.x, position.y) == point
        assert [c.mission_id for c in sight(wid, actor, point).contacts] == [mid]
        assert foreign_mid != mid
        with sessions() as db:
            with pytest.raises(HTTPException) as denied:
                read(db, other, actor)
            assert denied.value.status_code == 404


@pytest.mark.parametrize('arguments', [{'width': True}, {'width': 0}, {'width': 33}, {'height': 33},
    {'x': True}, {'x': -1}, {'y': 256}, {'offset': True}, {'offset': -1}, {'offset': 100001},
    {'limit': 0}, {'limit': 51}, {'limit': True}])
def test_invalid_scope_page_is_rejected_before_any_world_lookup(arguments):
    with sessions() as db:
        with pytest.raises(ValueError):
            read(db, uuid4(), uuid4(), **arguments)
