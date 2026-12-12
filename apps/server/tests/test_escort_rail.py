"""Internal train reservations with explicit source, force, track damage and clock fixtures."""
from uuid import uuid4

import pytest

from app.database import sessions
from app.diplomacy.escort_planning import reserve
from app.economy.kernel import replan_city
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.logistics.disruption import waiting_since
from app.military.models import Army, UnitStack
from tests.test_city import player
from tests.test_city_attacks import at
from tests.test_escort_permissions import scenario, issue
from tests.test_interception_paid_air import finish
from tests.test_rail_disruption import damage
from tests.test_rail_permissions import consent
from tests.test_rail_shipments import context


@pytest.mark.parametrize("action", ["repair", "revoke", "normal", "late_repair"])
def test_escort_train_physical_retry(action):
    with player() as owner, player() as provider:
        wid, cid, pid, actor, convoy = scenario(owner, provider, retry_seconds=60 if action == 'repair' else None)
        mid = None
        edge = None
        try:
            assert consent(owner, wid, pid).status_code == 200
            issue(wid, actor, convoy, pid)
            with sessions.begin() as db:
                world, city, catalog, now = context(db, wid, pid)
                army = Army(id=uuid4(), world_id=wid, city_id=pid, account_id=city.account_id,
                            name='Escort train', kind='field', status='stationed')
                db.add(army)
                db.flush()
                db.add(UnitStack(world_id=wid, army_id=army.id, unit='freight_train', count=1, wound_milli=0))
                db.flush()
                replan_city(db, world, city, catalog)
                trip = reserve(db, world, city, army.id, convoy, now, uuid4())
                plan = decode(trip)
                due = trip.due_us
                identifier = trip.id
            mid = identifier
            assert plan.algorithm == 'rail-travel-1'
            if action != 'normal':
                edge = plan.points[:2]
                damage(wid, pid, *edge, 0)
                at(wid, due)
                with sessions() as db:
                    trip = db.get(Mission, mid)
                    assert trip.step == 0 and waiting_since(trip) == due
                    retry = trip.due_us
                    stock = trip.supplies['food']
                if action == 'revoke':
                    issue(wid, actor, convoy, pid, False)
                else:
                    damage(wid, pid, *edge, 1000)
                at(wid, retry)
                with sessions() as db:
                    trip = db.get(Mission, mid)
                    assert waiting_since(trip) is None and trip.step == 0
                    if action == 'repair':
                        assert trip.due_us >= retry + plan.durations_us[0]
                        assert trip.supplies['food'] < stock
                    else:
                        if action == 'late_repair':
                            assert db.get(Mission, convoy).status == 'completed'
                        assert trip.status == 'completed' and trip.outcome == 'escort_unavailable'
                        assert trip.recalled_us is None
            finish(wid, mid)
            with sessions() as db:
                trip = db.get(Mission, mid)
                assert decode(trip).points[trip.step] == plan.points[0]
                if action == 'normal':
                    assert trip.outcome == 'escorted'
        finally:
            if edge:
                damage(wid, pid, *edge, 1000)
            if mid:
                finish(wid, mid)
            finish(wid, convoy)
