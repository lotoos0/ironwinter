"""Real durable train waits, chronological foreign repair and supply loss; isolated damage fixtures."""
from uuid import uuid4

from sqlalchemy import func, select

from app.cities.models import Ledger
from app.database import sessions
from app.economy.kernel import settle_timeline
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.logistics import work
from app.logistics.models import RailTrack
from app.market.models import MarketOrder
from app.military.models import Army, UnitStack
from app.simulation.models import Job
from tests.test_city import player
from tests.test_market_shipments import send
from tests.test_rail_permissions import consent
from tests.test_rail_shipments import advance_to, context, setup
from tests.test_recall import recall


def damage(wid, cid, a, b, condition):
    a, b = min(a, b), max(a, b)
    with sessions.begin() as db:
        world, city, catalog, at = context(db, wid, cid)
        settle_timeline(db, world, city, catalog, at)
        track = db.scalar(select(RailTrack).where(RailTrack.world_id == wid,
            RailTrack.a_x == a[0], RailTrack.a_y == a[1], RailTrack.b_x == b[0], RailTrack.b_y == b[1]))
        track.condition = condition  # Test boundary only; no unprotected player damage endpoint.
        return track.id


def depart(owner, peer):
    wid, oid, pid, aid, tid, points = setup(owner, peer)
    assert consent(peer, wid, oid).status_code == 200
    mid = send(wid, oid, aid, tid)
    with sessions() as db:
        mission = db.get(Mission, mid)
        plan = decode(mission)
        first = mission.due_us
        arrival = mission.started_us + sum(plan.durations_us[:plan.turn_index])
    return wid, oid, pid, aid, tid, points, mid, first, arrival


def test_foreign_paid_repair_orders_before_retry_and_resumes_a_real_leg_without_early_delivery():
    with player() as owner, player() as peer:
        wid, oid, pid, aid, tid, points, mid, first, arrival = depart(owner, peer)
        track_id = damage(wid, pid, points[1], points[2], 499)
        advance_to(wid, arrival)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.step == 1 and mission.operation['rail_wait_since_us'] == arrival
            first_retry = mission.due_us
            stock = dict(mission.supplies)
        view = owner.get(f'/api/v1/worlds/{wid}/missions').json()[0]
        assert view['rail_blocked'] is True and view['return_us'] is None
        order_view = peer.get(f'/api/v1/worlds/{wid}/market').json()['orders'][0]
        assert order_view['rail_blocked'] is True and order_view['estimated_arrival_us'] is None
        with sessions.begin() as db:
            world, city, catalog, at = context(db, wid, pid)
            settle_timeline(db, world, city, catalog, at)
            job = work.start_repair(db, world, city, catalog, 2, uuid4(), (track_id,), at)
            repair_id = job.id
            second_retry = first_retry + catalog.rail.blocked_retry_seconds * 1000000
        # One large offline jump: the first retry precedes repair completion,
        # the second follows it. A future-state leak would deliver too early;
        # city-only late repair would incorrectly remain blocked at retry two.
        advance_to(wid, second_retry)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert db.get(Job, repair_id).status == 'completed'
            assert first_retry < db.get(Job, repair_id).due_us < second_retry
            assert mission.step == 1 and 'rail_wait_since_us' not in mission.operation
            assert mission.due_us > second_retry and mission.supplies['food'] < stock['food']
            assert db.get(MarketOrder, tid).phase == 'transit'
            new_arrival = mission.due_us
        advance_to(wid, new_arrival)
        with sessions() as db:
            order = db.get(MarketOrder, tid)
            assert order.delivered_milli == 10000 and order.settled_us == new_arrival
            mission = db.get(Mission, mid)
            home = mission.due_us + sum(decode(mission).durations_us[mission.step + 1:]) * 2
        advance_to(wid, home)
        with sessions() as db:
            assert db.get(Mission, mid).status == 'completed'
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'market_goods_delivered')) == 1


def test_source_blocked_recall_returns_zero_legs_and_refunds_without_teleportation():
    with player() as owner, player() as peer:
        wid, oid, pid, aid, tid, points, mid, first, _ = depart(owner, peer)
        damage(wid, oid, points[0], points[1], 0)
        advance_to(wid, first)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.step == 0
            retry = mission.due_us
        assert recall(owner, wid, mid).status_code == 200
        advance_to(wid, retry)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status == 'completed' and decode(mission).points == (points[0],)
            assert 'rail_wait_since_us' not in mission.operation
            assert db.get(Army, aid).status == 'stationed'
            order = db.get(MarketOrder, tid)
            assert order.delivered_milli == 0 and order.buyer_refund_milli == 7500
            assert db.scalar(select(func.sum(Ledger.delta)).where(Ledger.world_id == wid,
                Ledger.reason == 'market_cargo_return', Ledger.resource == 'steel')) == 10000


def test_blocked_train_consumes_stock_and_actual_hunger_destroys_carrier_refunding_undelivered_goods():
    with player() as owner, player() as peer:
        wid, oid, pid, aid, tid, points, mid, first, _ = depart(owner, peer)
        damage(wid, oid, points[0], points[1], 0)
        advance_to(wid, first + 4000 * 1000000)
        with sessions() as db:
            mission = db.get(Mission, mid)
            order = db.get(MarketOrder, tid)
            assert mission.status == 'completed' and mission.outcome == 'destroyed'
            assert mission.step == 0 and 'rail_wait_since_us' not in mission.operation
            assert db.get(UnitStack, (wid, aid, 'freight_train')).count == 0
            assert order.delivered_milli == 0 and order.buyer_refund_milli == 7500


def test_return_track_loss_cannot_reverse_already_delivered_goods_or_earned_payment():
    with player() as owner, player() as peer:
        wid, oid, pid, aid, tid, points, mid, first, arrival = depart(owner, peer)
        advance_to(wid, arrival)
        damage(wid, pid, points[1], points[2], 0)
        advance_to(wid, arrival + 4200 * 1000000)
        with sessions() as db:
            mission = db.get(Mission, mid)
            order = db.get(MarketOrder, tid)
            assert mission.status == 'completed' and mission.outcome == 'destroyed'
            assert order.delivered_milli == 10000 and order.seller_credits_milli == 7500
            assert order.buyer_refund_milli == 0
