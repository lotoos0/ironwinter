"""Actual host dismissal commands, native scope, independent owned return."""
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.cities.models import City
from app.database import sessions
from app.diplomacy.reinforcement_dismissal import dismiss
from app.diplomacy.reinforcement_models import ReinforcementDismissal, ReinforcementStation
from app.diplomacy.reinforcement_permissions import current
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.military.models import UnitLedger, UnitStack
from app.worlds.models import World, WorldClock
from app.worlds.schemas import Command
from app.worlds.service import execute_command, visible_world
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_dispatch import scenario
from tests.test_reinforcement_runtime import launched, send


def issue(wid, actor, mid, *, key=None, revision=None):
    body, key = Command(expected_revision=revision), key or uuid4()
    with sessions() as db:
        return execute_command(db, actor, key, ['dismiss', str(wid), str(mid), body.model_dump(mode='json')],
            lambda: dismiss(db, visible_world(db, wid, actor, lock=True), actor, mid, body))


@pytest.mark.parametrize('arrived', [False, True], ids=['approach', 'station'])
def test_dismissal_physically_returns_without_revoking_consent_or_forging_owner_recall(arrived):
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, _, body, _, _, mid, plan, arrival = launched(operator, host, provider)
        with sessions() as db:
            host_actor = db.get(City, body.recipient_city_id).account_id
            first = db.get(Mission, mid).due_us
        cut = arrival+123000000 if arrived else first//2
        at(wid, cut)
        with sessions() as db:
            old_stock = stock_state(db.get(Mission, mid), plan)
            old_food = db.get(Mission, mid).supplies['food']
            permission = current(db, db.get(World, wid), body.recipient_city_id, cid).id
        key = uuid4()
        result = issue(wid, host_actor, mid, key=key)
        assert issue(wid, host_actor, mid, key=key) == result
        if not arrived:
            with sessions() as db:
                assert db.get(Mission, mid).step == 0
                assert db.get(Mission, mid).due_us == first
                assert db.get(ReinforcementStation, (wid, mid)).closed_us is None
        at(wid, cut if arrived else first)
        with sessions() as db:
            trip, station = db.get(Mission, mid), db.get(ReinforcementStation, (wid, mid))
            assert trip.status == 'returning' and trip.recall_requested_us is None
            assert trip.outcome == 'reinforcement_dismissed' and station.outcome == 'dismissed'
            assert station.closed_us == (cut if arrived else first)
            assert decode(trip).points[-1] == plan.points[0]
            assert current(db, db.get(World, wid), body.recipient_city_id, cid).id == permission
            fact = db.get(ReinforcementDismissal, (wid, mid))
            assert fact.issued_us == cut and fact.recipient_account_id == host_actor
            if arrived:
                from app.economy.engine import FACTOR
                assert trip.supplies['food'] == old_food-old_stock.food_rate*123000000*FACTOR
        finish(wid, mid)
        assert issue(wid, host_actor, mid, key=key) == result
        with sessions() as db:
            before = db.get(WorldClock, wid).revision
        issue(wid, host_actor, mid)  # desired-state no-op, not another order
        with sessions() as db:
            assert db.get(WorldClock, wid).revision == before
            assert db.scalar(select(func.count()).select_from(ReinforcementDismissal).where(
                ReinforcementDismissal.world_id == wid)) == 1


def test_private_owner_scope_stale_revision_and_native_immutable_recipient_evidence():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, actor, body, _, _, mid, _, arrival = launched(operator, host, provider)
        with sessions() as db:
            host_actor = db.get(City, body.recipient_city_id).account_id
        for outsider, target, code in [(actor, mid, 'reinforcement_not_found'),
                (host_actor, uuid4(), 'reinforcement_not_found')]:
            with pytest.raises(HTTPException) as denied:
                issue(wid, outsider, target)
            assert denied.value.detail == code
        with pytest.raises(HTTPException) as denied:
            issue(wid, host_actor, mid, revision=0)
        assert denied.value.detail == 'revision_conflict'
        with sessions() as db:
            assert db.get(ReinforcementDismissal, (wid, mid)) is None
            with pytest.raises(DBAPIError):
                db.execute(text('INSERT INTO reinforcement_dismissals '
                    '(world_id,mission_id,recipient_city_id,recipient_account_id,issued_us,revision) '
                    'SELECT :world,:mission,id,account_id,0,0 FROM cities '
                    'WHERE world_id=:world AND account_id=:provider'), {'world': wid, 'mission': mid, 'provider': actor})
            db.rollback()
        at(wid, arrival)
        issue(wid, host_actor, mid)
        for sql in ['UPDATE reinforcement_dismissals SET issued_us=issued_us+1', 'DELETE FROM reinforcement_dismissals']:
            with sessions() as db:
                with pytest.raises(DBAPIError):
                    db.execute(text(sql+' WHERE world_id=:world AND mission_id=:mission'), {'world': wid, 'mission': mid})
                db.rollback()
        finish(wid, mid)


def test_selective_dismissal_leaves_other_same_provider_station_unchanged():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, actor, body = scenario(operator, host, provider, maximum_orders=2)
        aid = UUID(command(provider, f'/{wid}/armies', {'name': 'Second source fixture army'}).json()['result']['army_id'])
        with sessions.begin() as db:
            db.scalar(select(World).where(World.id == wid).with_for_update())
            db.add(UnitStack(world_id=wid, army_id=aid, unit='frost_riflemen', count=5, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=aid, unit='frost_riflemen', delta=5,
                reason='reinforcement_force_fixture', correlation_id=uuid4(), game_us=0))
        mids = [UUID(send(wid, actor, b, uuid4()).result['mission_id'])
            for b in [body, body.model_copy(update={'army_id': aid})]]
        with sessions() as db:
            trip = db.get(Mission, mids[0])
            plan = decode(trip)
            arrival = trip.started_us+sum(plan.durations_us[:plan.turn_index])
            host_actor = db.get(City, body.recipient_city_id).account_id
        at(wid, arrival+123000000)
        with sessions() as db:
            other = db.get(Mission, mids[1])
            untouched = (other.due_us, other.step, dict(other.supplies))
        issue(wid, host_actor, mids[0])
        at(wid, arrival+123000000)
        with sessions() as db:
            assert db.get(ReinforcementStation, (wid, mids[0])).outcome == 'dismissed'
            other = db.get(Mission, mids[1])
            assert (other.due_us, other.step, other.supplies) == untouched
            assert db.get(ReinforcementStation, (wid, mids[1])).closed_us is None
            assert db.get(ReinforcementDismissal, (wid, mids[1])) is None
        for mid in mids:
            finish(wid, mid)


def test_concurrent_host_commands_create_one_fact_and_repeat_original_receipt_after_return():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival+123000000)
        with sessions() as db:
            actor = db.get(City, body.recipient_city_id).account_id
            before = db.get(WorldClock, wid).revision
        key = uuid4()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(issue, wid, actor, mid, key=key) for _ in range(2)]
            results = [future.result(timeout=30) for future in futures]
        assert results[0] == results[1]
        with sessions() as db:
            assert db.get(WorldClock, wid).revision == before+1
            assert db.scalar(select(func.count()).select_from(ReinforcementDismissal).where(
                ReinforcementDismissal.world_id == wid)) == 1
        finish(wid, mid)
        assert issue(wid, actor, mid, key=key) == results[0]


def test_expired_station_rejects_new_host_dismissal_without_history_or_forged_recall():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival+3600000000)
        with sessions() as db:
            actor = db.get(City, body.recipient_city_id).account_id
            revision = db.get(WorldClock, wid).revision
        with pytest.raises(HTTPException) as denied:
            issue(wid, actor, mid)
        assert denied.value.detail == 'reinforcement_not_dismissible'
        with sessions() as db:
            assert db.get(ReinforcementDismissal, (wid, mid)) is None
            assert db.get(ReinforcementStation, (wid, mid)).outcome == 'expired'
            assert db.get(Mission, mid).recall_requested_us is None
            assert db.get(WorldClock, wid).revision == revision
        finish(wid, mid)
