"""Actual financial writes/constraints; courier rows are isolated DB fixtures.

These tests do not claim that a market shipment has traversed the world queue.
Physical dispatch/arrival application integration has its own subsequent gate.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.cities.models import Balance, City, Ledger
from app.combat.engine import Stack
from app.combat.snapshot import fingerprint
from app.database import sessions
from app.exploration.mission_queue import plan_adapter
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.travel import initial_supplies, plan_travel
from app.market import escrow, persistence
from app.market.models import MarketOffer, MarketOrder
from app.military.models import Army, UnitStack
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_city import admin_command, command, player
from tests.test_commanders_api import acquire, listing
from tests.test_outpost_persistence import scenario


def pair(seller, buyer, *, mode='public'):
    wid, _ = scenario(seller, with_post=False, mode=mode, ruleset='civic-progression-1')
    assert command(buyer, f'/{wid}/join', {'city_name': 'Trade Buyer', 'faction': 'iron_rail'}).status_code == 200
    with sessions() as db:
        cities = list(db.scalars(select(City).where(City.world_id == wid).order_by(City.name)))
        sender = next(c for c in cities if c.name == 'Remote Hearth')
        receiver = next(c for c in cities if c.name == 'Trade Buyer')
        return wid, sender.id, receiver.id


def context(db, wid, cid):
    world = db.scalar(select(World).where(World.id == wid).with_for_update())
    return world, db.get(City, cid), world_catalog(db, world)


def reserved(wid, sid, bid, quantity=10000):
    with sessions.begin() as db:
        world, seller, catalog = context(db, wid, sid)
        offer = persistence.create_offer(db, world, seller, catalog, uuid4(), 'steel', quantity, 750, 0)
        order = persistence.reserve_order(db, world, db.get(City, bid), catalog, offer, uuid4(), quantity, 0)
        return offer.id, order.id


def courier(db, world, seller, buyer, catalog, order, kind='market_delivery'):
    """Valid owned army/route fixture; no production spawning command is exposed."""
    origin, target = db.get(CityPosition, (world.id, seller.id)), db.get(CityPosition, (world.id, buyer.id))
    army = Army(id=uuid4(), world_id=world.id, city_id=seller.id, account_id=seller.account_id,
                name='Trade persistence courier fixture', kind='field', status='deployed')
    db.add(army)
    db.flush()
    db.add(UnitStack(world_id=world.id, army_id=army.id, unit='supply_crawler', count=1, wound_milli=0))
    plan = plan_travel(world.seed, catalog.exploration, catalog.military,
        (Stack('courier', 'supply_crawler', 1),), (origin.x, origin.y), (target.x, target.y), 0)
    payload = plan_adapter.dump_python(plan, mode='json')
    mission = Mission(id=uuid4(), world_id=world.id, city_id=seller.id, account_id=seller.account_id,
        army_id=army.id, catalog_id=world.catalog_id, kind=kind, status='outbound', started_us=0,
        settled_us=0, due_us=plan.durations_us[0], step=0, plan=payload, plan_hash=fingerprint(payload),
        supplies=initial_supplies(plan), returned={}, loot={order.resource: order.quantity_milli})
    db.add(mission)
    db.flush()
    return mission


def test_real_goods_and_credit_reservations_cancel_and_withdraw_are_conserved_once():
    with player(admin=True) as seller, player() as buyer:
        wid, sid, bid = pair(seller, buyer)
        oid, tid = reserved(wid, sid, bid)
        with sessions.begin() as db:
            world, sender, catalog = context(db, wid, sid)
            order, offer = db.get(MarketOrder, tid), db.get(MarketOffer, oid)
            assert db.get(Balance, (wid, sid, 'steel')).amount == 2990000
            assert db.get(Balance, (wid, bid, 'credits')).amount == 492500
            assert (offer.available_milli, offer.allocated_milli) == (0, 10000)
            assert persistence.cancel_order(db, world, sender, order, 0)
            assert not persistence.cancel_order(db, world, sender, order, 0)
            assert (offer.available_milli, offer.allocated_milli) == (10000, 0)
            assert persistence.claim_payment(db, world, db.get(City, bid), catalog, order, 0) == 7500
            assert persistence.claim_payment(db, world, db.get(City, bid), catalog, order, 0) == 0
            offer.is_open = False
            assert persistence.withdraw_goods(db, world, sender, catalog, offer, 0) == 10000
            assert persistence.withdraw_goods(db, world, sender, catalog, offer, 0) == 0
        with sessions() as db:
            assert db.get(Balance, (wid, sid, 'steel')).amount == 3000000
            assert db.get(Balance, (wid, bid, 'credits')).amount == 500000
            assert persistence.load(db.get(MarketOrder, tid)).held_milli == 0
            sums = dict(db.execute(select(Ledger.resource, func.sum(Ledger.delta)).where(
                Ledger.world_id == wid, Ledger.reason.like('market_%')).group_by(Ledger.resource)).all())
            assert sums == {'steel': 0, 'credits': 0}


def test_persistent_partial_settlement_concurrent_claim_and_transaction_failure_do_not_duplicate_money():
    with player(admin=True) as seller, player() as buyer:
        wid, sid, bid = pair(seller, buyer)
        _, tid = reserved(wid, sid, bid)
        receipt = uuid4()
        with sessions.begin() as db:
            world, sender, catalog = context(db, wid, sid)
            order = db.get(MarketOrder, tid)
            mission = courier(db, world, sender, db.get(City, bid), catalog, order)
            persistence.attach_shipment(db, order, mission, 0)
            assert persistence.finalize_order(db, order, escrow.Delivery(10000, 8000, 6000), receipt, 0)
        with pytest.raises(RuntimeError, match='interrupted'):
            with sessions.begin() as db:
                world, sender, catalog = context(db, wid, sid)
                assert persistence.claim_payment(db, world, sender, catalog, db.get(MarketOrder, tid), 0) == 4500
                raise RuntimeError('interrupted after credit/claim/ledger writes')
        def claim_seller():
            with sessions.begin() as db:
                world, sender, catalog = context(db, wid, sid)
                return persistence.claim_payment(db, world, sender, catalog, db.get(MarketOrder, tid), 0)
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(lambda _: claim_seller(), range(2))) == [0, 4500]
        with sessions.begin() as db:
            world, receiver, catalog = context(db, wid, bid)
            order = db.get(MarketOrder, tid)
            assert not persistence.finalize_order(db, order, escrow.Delivery(10000, 8000, 6000), receipt, 0)
            assert persistence.claim_payment(db, world, receiver, catalog, order, 0) == 3000
            assert persistence.load(order).held_milli == 0
        with sessions() as db:
            assert db.get(Balance, (wid, sid, 'credits')).amount == 504500
            assert db.get(Balance, (wid, bid, 'credits')).amount == 495500
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.world_id == wid, Ledger.reason == 'market_sale_claim')) == 1


def test_full_credit_storage_preserves_claim_until_real_spending_frees_room():
    with player(admin=True) as seller, player(admin=True) as buyer:
        wid, sid, bid = pair(seller, buyer, mode='development')
        _, tid = reserved(wid, sid, bid)
        with sessions.begin() as db:
            world, sender, catalog = context(db, wid, sid)
            order = db.get(MarketOrder, tid)
            mission = courier(db, world, sender, db.get(City, bid), catalog, order)
            persistence.attach_shipment(db, order, mission, 0)
            persistence.finalize_order(db, order, escrow.Delivery(10000, 10000, 10000), uuid4(), 0)
        # Explicit audited boundary fixture; not normal economic progression evidence.
        filled = admin_command(seller, f'/worlds/{wid}/resources', {'city_id': str(sid),
            'amounts': {'credits': 19500000}, 'reason': 'Fill credit storage to verify retained escrow claims'})
        assert filled.status_code == 200, filled.text
        with sessions.begin() as db:
            world, sender, catalog = context(db, wid, sid)
            order = db.get(MarketOrder, tid)
            assert persistence.claim_payment(db, world, sender, catalog, order, 0) == 0
            assert persistence.load(order).held_milli == 7500
        candidate = min(listing(seller, wid)['candidates'], key=lambda c: c['credits_milli'])
        assert acquire(seller, wid, candidate['id']).status_code == 200
        with sessions.begin() as db:
            world, sender, catalog = context(db, wid, sid)
            assert persistence.claim_payment(db, world, sender, catalog, db.get(MarketOrder, tid), 0) == 7500


def test_recorded_financial_outcome_and_claims_cannot_be_rewound():
    with player(admin=True) as seller, player() as buyer:
        wid, sid, bid = pair(seller, buyer)
        _, tid = reserved(wid, sid, bid)
        with sessions.begin() as db:
            world, sender, catalog = context(db, wid, sid)
            order = db.get(MarketOrder, tid)
            mission = courier(db, world, sender, db.get(City, bid), catalog, order)
            persistence.attach_shipment(db, order, mission, 0)
            persistence.finalize_order(db, order, escrow.Delivery(10000, 10000, 10000), uuid4(), 0)
            before = persistence.load(order)
            assert persistence.claim_payment(db, world, sender, catalog, order, 0) == 7500
            with pytest.raises(ValueError, match='rewound'):
                persistence.save(order, before)
            with pytest.raises(ValueError, match='settlement cannot change'):
                persistence.save(order, replace(before, settlement=None))
            assert persistence.load(order).held_milli == 0
        with sessions() as db:
            assert db.get(MarketOrder, tid).seller_claimed_milli == 7500


def test_duplicate_settlement_receipt_on_another_contract_rolls_back_both_writes():
    with player(admin=True) as seller, player() as buyer:
        wid, sid, bid = pair(seller, buyer)
        with sessions.begin() as db:
            world, sender, catalog = context(db, wid, sid)
            receiver = db.get(City, bid)
            offer = persistence.create_offer(db, world, sender, catalog, uuid4(), 'steel', 20000, 750, 0)
            identifiers = []
            for _ in range(2):
                order = persistence.reserve_order(db, world, receiver, catalog, offer, uuid4(), 10000, 0)
                mission = courier(db, world, sender, receiver, catalog, order)
                persistence.attach_shipment(db, order, mission, 0)
                identifiers.append(order.id)
        receipt = uuid4()
        with pytest.raises(IntegrityError):
            with sessions.begin() as db:
                context(db, wid, sid)
                for identifier in identifiers:
                    persistence.finalize_order(db, db.get(MarketOrder, identifier),
                        escrow.Delivery(10000, 10000, 10000), receipt, 0)
        with sessions() as db:
            for identifier in identifiers:
                order = db.get(MarketOrder, identifier)
                assert order.phase == 'transit' and order.settlement_event is None
                assert persistence.load(order).held_milli == 7500
            assert db.get(Balance, (wid, bid, 'credits')).amount == 485000
            assert db.get(Balance, (wid, sid, 'credits')).amount == 500000


def test_reservation_rollback_stale_time_and_oversell_rejection_preserve_stock():
    with player(admin=True) as seller, player() as buyer:
        wid, sid, bid = pair(seller, buyer)
        identifier = uuid4()
        with pytest.raises(RuntimeError):
            with sessions.begin() as db:
                world, sender, catalog = context(db, wid, sid)
                offer = persistence.create_offer(db, world, sender, catalog, identifier, 'steel', 10000, 750, 0)
                persistence.reserve_order(db, world, db.get(City, bid), catalog, offer, uuid4(), 10000, 0)
                raise RuntimeError('interrupt reservations')
        with sessions() as db:
            assert db.get(MarketOffer, identifier) is None
            assert db.get(Balance, (wid, sid, 'steel')).amount == 3000000
            assert db.get(Balance, (wid, bid, 'credits')).amount == 500000
        with sessions.begin() as db:
            world, sender, catalog = context(db, wid, sid)
            with pytest.raises(ValueError, match='exact settled'):
                persistence.create_offer(db, world, sender, catalog, uuid4(), 'steel', 1, 1, 1)
            offer = persistence.create_offer(db, world, sender, catalog, uuid4(), 'steel', 10000, 750, 0)
            oid = offer.id
        def reserve():
            try:
                with sessions.begin() as db:
                    world, receiver, catalog = context(db, wid, bid)
                    persistence.reserve_order(db, world, receiver, catalog, db.get(MarketOffer, oid), uuid4(), 10000, 0)
                return 200
            except HTTPException as error:
                return error.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(lambda _: reserve(), range(2))) == [200, 409]
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(MarketOrder).where(MarketOrder.offer_id == oid)) == 1
            assert db.get(Balance, (wid, bid, 'credits')).amount == 492500


def test_database_world_owner_terms_price_and_mission_kind_are_enforced():
    with player(admin=True) as seller, player() as buyer, player() as stranger:
        wid, sid, bid = pair(seller, buyer)
        assert command(stranger, f'/{wid}/join', {'city_name': 'Trade Stranger', 'faction': 'foundry'}).status_code == 200
        oid, tid = reserved(wid, sid, bid)
        foreign_wid, _ = scenario(seller, with_post=False, mode='development')
        with sessions() as db:
            foreign_city = db.scalar(select(City).where(City.world_id == foreign_wid))
            foreign_city_id = foreign_city.id
            foreign_catalog_id = db.get(World, foreign_wid).catalog_id
            world, sender, _ = context(db, wid, sid)
            outsider = db.scalar(select(City).where(City.world_id == wid, City.name == 'Trade Stranger'))
            outsider_id, outsider_account_id = outsider.id, outsider.account_id
            with pytest.raises(HTTPException) as denied:
                persistence.own_order(db, world, outsider, tid)
            assert denied.value.status_code == 404
            with pytest.raises(HTTPException):
                persistence.own_offer(db, world, db.get(City, bid), oid)
        for changes in [dict(unit_price_milli=751), dict(resource='food'), dict(payment_milli=7501),
                        dict(buyer_city_id=sid), dict(buyer_city_id=outsider_id),
                        dict(seller_account_id=outsider_account_id), dict(quantity_milli=0),
                        dict(world_id=foreign_wid), dict(buyer_city_id=foreign_city_id),
                        dict(catalog_id=foreign_catalog_id)]:
            with pytest.raises(IntegrityError):
                with sessions.begin() as db:
                    order = db.get(MarketOrder, tid)
                    for name, value in changes.items():
                        setattr(order, name, value)
                    db.flush()
        with pytest.raises(IntegrityError):
            with sessions.begin() as db:
                world, sender, catalog = context(db, wid, sid)
                order = db.get(MarketOrder, tid)
                mission = courier(db, world, sender, db.get(City, bid), catalog, order, kind='scout')
                order.mission_id, order.dispatched_us, order.phase = mission.id, 0, 'transit'
                db.flush()
        with sessions() as db:
            assert db.get(MarketOrder, tid).phase == 'awaiting_dispatch'

