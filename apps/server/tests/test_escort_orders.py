"""Internal committed escort movement and rollback-only order forgery checks.

Source/initial force/geometry/clock and rollback-only scout classification are
explicit fixtures. Scouts pay/reserve actual supplies; their order candidate
classification and records always roll back before ordinary physical cleanup.
"""
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.database import sessions
from app.diplomacy.escort_models import EscortOrder, EscortPermit
from app.exploration.mission_queue import apply_step, decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.cities.models import City, Ledger
from app.military.models import UnitLedger, UnitStack
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_escort_permissions import scenario, issue
from tests.test_interception_paid_air import finish


def candidates(owner, provider, count=1, *, check_plan=False):
    wid, cid, pid, actor, convoy = scenario(owner, provider, orders=1)
    issue(wid, actor, convoy, pid)
    mids = []
    for index in range(count):
        response = command(provider, f'/{wid}/armies', {'name':'Escort acceptance boundary '+str(index)})
        assert response.status_code == 200, response.text
        army = UUID(response.json()['result']['army_id'])
        with sessions.begin() as db:
            db.add(UnitStack(world_id=wid, army_id=army, unit='frost_riflemen', count=5, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=army, unit='frost_riflemen', delta=5,
                reason='escort_acceptance_force_fixture', correlation_id=uuid4(), game_us=db.get(WorldClock, wid).game_us))
            pos = db.get(CityPosition, (wid, cid))
            point = (pos.x, pos.y)
        if check_plan:
            try:
                check_approach(wid, convoy, pid, army, provider, actor, check_plan)
            finally:
                finish(wid, convoy)
            return wid, convoy, mids
        response = command(provider, f'/{wid}/missions/scout', {'army_id':str(army), 'x':point[0], 'y':point[1]})
        assert response.status_code == 200, response.text
        mids.append(UUID(response.json()['result']['mission_id']))
    return wid, convoy, mids


@pytest.mark.parametrize("outcome", ["escorted", "escort_unavailable", "recalled"])
def test_provider_approach_to_market_train(outcome):
    with player() as owner, player() as provider:
        candidates(owner, provider, check_plan=outcome)


def check_approach(wid, convoy, pid, army, provider, actor, outcome):
    from app.diplomacy.escort_planning import approach, reserve, windows
    from app.cities.models import Balance
    with sessions() as db:
        world = db.get(World, wid, with_for_update=True)
        trip = db.get(Mission, convoy)
        now = db.get(WorldClock, wid).game_us
        before = dict(trip.supplies)
        grant, plan = approach(db, world, db.get(City, pid), army, convoy, now)
        assert db.get(EscortPermit, grant).provider_city_id == pid
        arrival = now + sum(plan.durations_us[:plan.turn_index])
        stops = list(windows(trip, 64))
        assert len(stops) == 4
        assert any(p == plan.points[plan.turn_index] and a <= arrival < b for p, a, b in stops)
        assert trip.supplies == before and not db.dirty
        city = db.get(City, pid)
        food = db.get(Balance, (wid, pid, 'food')).amount
        mid = reserve(db, world, city, army, convoy, now, uuid4()).id
        db.expire_all()
        assert decode(db.get(Mission, mid)) == plan
        assert db.get(EscortOrder, (wid, mid)).permission_id == grant
        # Deployment also reallocates city buffers. Isolate the actual mission debit.
        assert list(db.scalars(select(Ledger.delta).where(
            Ledger.world_id == wid, Ledger.city_id == pid, Ledger.resource == 'food',
            Ledger.correlation_id == mid, Ledger.reason == 'mission_supply_reservation'
        ))) == [-plan.costs['food']]
        db.rollback()
        assert db.get(Mission, mid) is None
        assert db.get(Balance, (wid, pid, 'food')).amount == food
        world = db.get(World, wid, with_for_update=True)
        mid = reserve(db, world, db.get(City, pid), army, convoy, now, uuid4()).id
        db.commit()
    try:
        if outcome == 'escort_unavailable':
            issue(wid, actor, convoy, pid, False)
            issue(wid, actor, convoy, pid)
        elif outcome == 'recalled':
            assert command(provider, f'/{wid}/missions/{mid}/recall', {}).status_code == 200
    finally:
        finish(wid, mid)
    with sessions() as db:
        completed = db.get(Mission, mid)
        assert completed.outcome == outcome
        assert completed.step == len(decode(completed).points)-1
        assert decode(completed).points[completed.step] == plan.points[0]
        assert (completed.recalled_us is not None) == (outcome == 'recalled')
        assert bool(completed.return_plan) == (outcome != 'escorted')


def accepted(db, wid, mid, convoy_id):
    trip, convoy = db.get(Mission, mid), db.get(Mission, convoy_id)
    trip.kind = 'escort'  # Explicit rollback-only classification, never a public launch.
    from app.combat.snapshot import fingerprint
    trip.plan = {**trip.plan, 'follow_end': trip.plan['turn_index']}
    trip.plan_hash = fingerprint(trip.plan)
    db.flush()
    plan = decode(trip)
    permit = db.scalar(select(EscortPermit).where(EscortPermit.world_id == wid,
        EscortPermit.convoy_mission_id == convoy_id, EscortPermit.provider_city_id == trip.city_id)
        .order_by(EscortPermit.revision.desc()).limit(1))
    return dict(world_id=wid, mission_id=mid, city_id=trip.city_id, account_id=trip.account_id,
        army_id=trip.army_id, catalog_id=trip.catalog_id, mission_kind='escort', issued_us=trip.started_us,
        plan_hash=trip.plan_hash, permission_id=permit.id, convoy_mission_id=convoy.id,
        convoy_city_id=convoy.city_id, convoy_account_id=convoy.account_id, convoy_army_id=convoy.army_id,
        convoy_kind=convoy.kind, convoy_started_us=convoy.started_us, convoy_plan_hash=convoy.plan_hash,
        convoy_route_hash=convoy.return_plan_hash if convoy.return_plan else convoy.plan_hash,
        convoy_step=convoy.step, convoy_settled_us=convoy.settled_us, convoy_due_us=convoy.due_us,
        convoy_status=convoy.status, x=plan.points[plan.turn_index][0], y=plan.points[plan.turn_index][1])


def test_native_exact_acceptance_rejects_identity_route_frame_and_point_substitution():
    with player() as owner, player() as provider:
        wid, convoy, mids = candidates(owner, provider)
        mid, = mids
        try:
            with sessions() as db:
                world = db.scalar(select(World).where(World.id == wid).with_for_update())
                values = accepted(db, wid, mid, convoy)
                changes = [{key:uuid4()} for key in ['world_id','mission_id','city_id','account_id','army_id',
                    'permission_id','convoy_mission_id','convoy_city_id','convoy_account_id','convoy_army_id']]
                changes += [{'catalog_id':'0'*64}, {'plan_hash':'0'*64}, {'convoy_plan_hash':'0'*64},
                    {'convoy_route_hash':'0'*64}, {'mission_kind':'scout'}, {'convoy_kind':'scout'},
                    {'issued_us':values['issued_us']+1}, {'convoy_started_us':values['convoy_started_us']+1},
                    {'convoy_step':values['convoy_step']+1}, {'convoy_settled_us':values['convoy_settled_us']+1},
                    {'convoy_due_us':values['convoy_due_us']+1}, {'convoy_status':'returning'},
                    {'x':(values['x']+1)%256}, {'y':(values['y']+1)%256}]
                for change in changes:
                    with pytest.raises(DBAPIError), db.begin_nested():
                        db.add(EscortOrder(**{**values, **change}))
                        db.flush()
                db.add(EscortOrder(**values))
                db.flush()
                trip = db.get(Mission, mid)
                assert db.scalar(select(Ledger.delta).where(Ledger.world_id == wid,
                    Ledger.correlation_id == mid, Ledger.reason == 'mission_supply_reservation')) < 0
                for statement in ['UPDATE escort_orders SET x=x+1', 'DELETE FROM escort_orders']:
                    with pytest.raises(DBAPIError), db.begin_nested():
                        db.execute(text(statement+' WHERE world_id=:world'), {'world':wid})
                with pytest.raises(RuntimeError, match='exact timeline boundary'):
                    apply_step(db, world, db.get(City, trip.city_id), world_catalog(db, world), trip)
                assert trip.step == 0 and trip.status == 'outbound'
                db.rollback()
        finally:
            for identifier in [*mids, convoy]:
                finish(wid, identifier)


def test_native_old_coupon_and_multiple_army_quota_are_not_bypassable():
    with player() as owner, player() as provider:
        wid, convoy, mids = candidates(owner, provider, count=2)
        try:
            with sessions() as db:
                db.scalar(select(World).where(World.id == wid).with_for_update())
                values = [accepted(db, wid, mid, convoy) for mid in mids]
                original = db.get(EscortPermit, values[0]['permission_id'])
                copied = {column.name:getattr(original, column.name) for column in EscortPermit.__table__.columns}
                for allowed in [False, True]:
                    with pytest.raises(DBAPIError), db.begin_nested():
                        clock = db.get(WorldClock, wid)
                        clock.revision += 1
                        db.flush()
                        db.add(EscortPermit(**{**copied, 'id':uuid4(), 'revision':clock.revision, 'allowed':allowed}))
                        db.flush()
                        db.add(EscortOrder(**values[0]))
                        db.flush()
                db.add(EscortOrder(**values[0]))
                db.flush()
                with pytest.raises(DBAPIError), db.begin_nested():
                    db.add(EscortOrder(**values[1]))
                    db.flush()
                db.rollback()
        finally:
            for identifier in [*mids, convoy]:
                finish(wid, identifier)
