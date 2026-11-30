"""Actual owned-track/consent/train/market timeline integration with explicit army/position fixtures."""
import copy
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.cities.models import City
from app.database import sessions
from app.economy.kernel import replan_city, settle_timeline
from app.exploration.geography import circle, region
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.service import observe
from app.logistics import work
from app.market import persistence, shipments
from app.market.models import MarketOrder
from app.military.models import Army, UnitStack
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import player
from tests.test_market_api import tick
from tests.test_market_shipments import send
from tests.test_rail_permissions import consent, setup as consent_setup
from tests.test_recall import recall


def context(db, wid, cid):
    world = db.scalar(select(World).where(World.id == wid).with_for_update())
    city, catalog, at = db.get(City, cid), world_catalog(db, world), db.get(WorldClock, wid).game_us
    settle_timeline(db, world, city, catalog, at)
    return world, city, catalog, at


def setup(owner, peer):
    wid, (oid, pid) = consent_setup(owner, peer, faction='iron_rail')
    with sessions.begin() as db:
        world, city, catalog, at = context(db, wid, oid)
        source = db.get(CityPosition, (wid, oid))
        dx = 1 if source.x < 128 else -1
        points = ((source.x, source.y), (source.x + dx, source.y), (source.x + 2 * dx, source.y))
        receiver = db.get(CityPosition, (wid, pid))
        receiver.x, receiver.y = points[-1]  # Explicit adjacent-city physical boundary fixture.
        other = db.get(City, pid)
        settle_timeline(db, world, other, catalog, at)
        other.region = region(points[-1])
        db.flush()
        replan_city(db, world, other, catalog)
        observe(db, world, city.account_id, circle(points[0], 2), at)
        observe(db, world, other.account_id, circle(points[-1], 2), at)
        work.start_build(db, world, city, catalog, 2, uuid4(), points[:2], at)
        work.start_build(db, world, other, catalog, 2, uuid4(), tuple(reversed(points[1:])), at)
        army = Army(id=uuid4(), world_id=wid, city_id=oid, account_id=city.account_id,
            name='Isolated rail carrier', kind='field', status='stationed')
        db.add(army)
        db.flush()
        # Valid owned train fixture, not a free production recruitment endpoint or normal acquisition proof.
        db.add(UnitStack(world_id=wid, army_id=army.id, unit='freight_train', count=1, wound_milli=0))
        db.flush()
        replan_city(db, world, city, catalog)
        aid = army.id
    tick(wid, 1200)
    with sessions.begin() as db:
        world, city, catalog, at = context(db, wid, oid)
        offer = persistence.create_offer(db, world, city, catalog, uuid4(), 'steel', 10000, 750, at)
        settle_timeline(db, world, db.get(City, pid), catalog, at)
        order = persistence.reserve_order(db, world, db.get(City, pid), catalog, offer, uuid4(), 10000, at)
        return wid, oid, pid, aid, order.id, points


def quote(wid, oid, aid, tid):
    with sessions() as db:
        world = db.get(World, wid)
        return shipments.quote(db, world, db.get(City, oid).account_id,
                               shipments.DispatchTrade(order_id=tid, army_id=aid))


def advance_to(wid, target):
    with sessions() as db:
        current = db.get(WorldClock, wid).game_us
    tick(wid, max(0, (target - current + 999999) // 1000000))


def test_real_owned_and_consented_tracks_deliver_train_cargo_once_after_revocation():
    with player() as owner, player() as peer:
        wid, oid, pid, aid, tid, points = setup(owner, peer)
        with pytest.raises(HTTPException) as missing:
            quote(wid, oid, aid, tid)
        assert missing.value.detail == 'rail_requires_tracks'
        granted = consent(peer, wid, oid)
        assert granted.status_code == 200, granted.text
        offered = quote(wid, oid, aid, tid)
        assert offered.modifiers.speed_permille == 0  # Iron Rail off-track penalty does not apply on real rails.
        assert offered.cargo_milli == 1725000 and offered.modifiers.cargo_permille == 150
        key = uuid4()
        mid = send(wid, oid, aid, tid, key=key)
        assert send(wid, oid, aid, tid, key=key) == mid
        with sessions() as db:
            mission = db.get(Mission, mid)
            plan = decode(mission)
            assert plan.algorithm == 'rail-travel-1'
            assert plan.points == (*points, *reversed(points[:-1]))
            authorization = copy.deepcopy(mission.operation)
            assert authorization['rail_authorization']['permits'][0]['id'] == granted.json()['result']['permission_id']
            arrival = mission.started_us + sum(plan.durations_us[:plan.turn_index])
            home = mission.started_us + plan.duration_us
        assert consent(peer, wid, oid, allowed=False).status_code == 200
        advance_to(wid, arrival)
        with sessions() as db:
            order = db.get(MarketOrder, tid)
            assert order.delivered_milli == 10000 and order.seller_credits_milli == 7500
            assert order.settled_us == arrival
            assert db.get(Mission, mid).operation == authorization
        advance_to(wid, home)
        with sessions.begin() as db:
            world, city, catalog, at = context(db, wid, oid)
            assert db.get(Mission, mid).status == 'completed'
            assert db.get(Army, aid).status == 'stationed'
            settle_timeline(db, world, city, catalog, at)
            assert persistence.claim_payment(db, world, city, catalog, db.get(MarketOrder, tid), at) == 7500
            assert persistence.claim_payment(db, world, city, catalog, db.get(MarketOrder, tid), at) == 0


def test_train_recall_uses_actual_traversed_track_prefix_and_refunds_before_delivery():
    with player() as owner, player() as peer:
        wid, oid, pid, aid, tid, points = setup(owner, peer)
        assert consent(peer, wid, oid).status_code == 200
        mid = send(wid, oid, aid, tid)
        with sessions() as db:
            mission = db.get(Mission, mid)
            original = copy.deepcopy(mission.plan)
            first = mission.due_us
        assert recall(owner, wid, mid).status_code == 200
        assert consent(peer, wid, oid, allowed=False).status_code == 200
        advance_to(wid, first)
        with sessions() as db:
            mission = db.get(Mission, mid)
            returning = decode(mission)
            assert mission.plan == original and returning.algorithm == 'rail-travel-1'
            assert returning.points == tuple(reversed(points[:2]))
            assert db.get(MarketOrder, tid).buyer_refund_milli == 7500
            end = mission.recalled_us + returning.duration_us
        advance_to(wid, end)
        with sessions() as db:
            assert db.get(Mission, mid).status == 'completed'
            assert db.get(MarketOrder, tid).delivered_milli == 0


def test_train_snapshot_tampering_is_rejected_without_advancing_or_crediting():
    with player() as owner, player() as peer:
        wid, oid, pid, aid, tid, _ = setup(owner, peer)
        assert consent(peer, wid, oid).status_code == 200
        mid = send(wid, oid, aid, tid)
        with sessions.begin() as db:
            mission = db.get(Mission, mid)
            operation = copy.deepcopy(mission.operation)
            bad = copy.deepcopy(operation)
            bad['rail_authorization']['city_id'] = str(pid)
            mission.operation = bad
        with sessions() as db, pytest.raises(RuntimeError, match='authorization integrity'):
            decode(db.get(Mission, mid))
        with sessions.begin() as db:
            mission = db.get(Mission, mid)
            assert mission.step == 0 and db.get(MarketOrder, tid).phase == 'transit'
            mission.operation = operation
            home = mission.started_us + decode(mission).duration_us
        advance_to(wid, home)
        with sessions() as db:
            assert db.get(Mission, mid).status == 'completed'
