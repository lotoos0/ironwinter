"""Physical draw settlement with explicit combat-profile/force/source fixtures.

Profiles force the conditions, never the simulator's result or its effects.
The shipment is a real paid order; all journeys use the native worker.
"""
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.combat.models import Battle, BattleRound
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.interception_battles import InterceptionBattle
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.market.models import MarketOrder
from app.military.models import UnitStack
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_combat import battle_setup, reports
from tests.test_interception_runtime import complete


@pytest.mark.parametrize('reason', ['no_eligible_targets', 'round_limit', 'mutual_annihilation'])
def test_native_field_draw_preserves_physical_goods_and_refunds_undelivered_trade(reason):
    data = load_catalog('interception-1').model_dump(exclude_unset=True)
    data['version'] = f'interception-draw-{reason}-fixture'
    unit = data['military']['units']['frost_riflemen']
    unit.update(soft_attack={'no_eligible_targets': 0, 'round_limit': 1,
        'mutual_annihilation': 1000000}[reason], hp=1000000 if reason == 'round_limit' else 100,
        hard_attack=0, air_attack=0, siege_attack=0, range=1, armor=0, counters={})
    source = Catalog.model_validate(data)
    with player(admin=True) as operator, player() as attacker, player() as defender:
        with patch('tests.test_interception_patrol_quote.load_catalog', return_value=source):
            wid, _, _, mid, tid, due = battle_setup(operator, attacker, defender,
                losing='attacker', interceptor_count=20, trade=True, trade_quantity=50000)
        with sessions() as db:
            original = {identifier: (db.get(Mission, identifier).plan_hash,
                tuple(db.get(Mission, identifier).plan['points'][0])) for identifier in (mid, tid)}
        at(wid, due)
        reports(wid, mid, attacker, defender)
        with sessions() as db:
            receipt = db.get(InterceptionBattle, (wid, mid))
            battle = db.get(Battle, receipt.attacker_battle_id)
            assert battle.result['winner'] == 'draw' and battle.result['reason'] == reason
            rounds = db.scalar(select(func.count()).select_from(BattleRound).where(
                BattleRound.world_id == wid, BattleRound.battle_id == battle.id))
            assert rounds == {'no_eligible_targets': 0, 'round_limit': 12, 'mutual_annihilation': 1}[reason]
            assert not receipt.loot
            order = db.scalar(select(MarketOrder).where(MarketOrder.mission_id == tid))
            assert order.phase == 'settled' and order.buyer_refund_milli == order.payment_milli
            assert order.delivered_milli == order.seller_credits_milli == 0
            order_id, refund = order.id, order.payment_milli
            for identifier in (mid, tid):
                trip = db.get(Mission, identifier)
                assert trip.plan_hash == original[identifier][0] and trip.recall_requested_us is None
                alive = db.scalar(select(func.sum(UnitStack.count)).where(UnitStack.army_id == trip.army_id))
                if reason == 'mutual_annihilation':
                    assert alive == 0 and trip.status == 'completed'
                else:
                    assert alive == 20 and trip.status == 'returning'
                    assert decode(trip).points[-1] == original[identifier][1]
        # Repeat the same due timestamp before either return; it cannot grant
        # another battle, refund or cargo transfer.
        at(wid, due)
        key = uuid4()
        claimed = command(attacker, f'/{wid}/market/orders/claim', {'order_id': str(order_id)}, key)
        assert claimed.status_code == 200 and claimed.json()['result']['claimed_milli'] == refund
        assert command(attacker, f'/{wid}/market/orders/claim', {'order_id': str(order_id)}, key).json() == claimed.json()
        complete(wid, mid)
        complete(wid, tid)
        with sessions() as db:
            trips = [db.get(Mission, identifier) for identifier in (mid, tid)]
            assert all(trip.status == 'completed' for trip in trips)
            assert sum(trip.delivered.get('steel', 0)
                + stock_state(trip, decode(trip)).abandoned.get('steel', 0) for trip in trips) == 50000*Q
            assert db.scalar(select(func.count()).select_from(InterceptionBattle).where(
                InterceptionBattle.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 2
            assert db.get(MarketOrder, order_id).buyer_claimed_milli == refund
