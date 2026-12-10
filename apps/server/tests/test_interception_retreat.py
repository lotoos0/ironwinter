"""Actual field retreat/draw/capacity; explicit source/force/low-morale boundaries.

No battle result is patched. Large cargo is a real paid offer/reservation and
shipment, not a balance or loot injection. The buyer is still the interceptor;
normal paid three-party progression remains a separate acceptance gate.
"""
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import City, Ledger
from app.combat.models import Battle, BattleRound
from app.database import sessions
from app.diplomacy.interception_battles import InterceptionBattle
from app.economy.engine import INVENTORY_DENOMINATOR as Q, Trace
from app.economy.persistence import load_state, save_state
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.market.models import MarketOrder
from app.military.models import UnitStack
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_combat import battle_setup, reports
from tests.test_interception_runtime import complete


@pytest.mark.parametrize('damage', [False, True], ids=['initial-retreat', 'damage-induced'])
@pytest.mark.parametrize('low', ['attacker', 'defender', 'both'])
def test_real_surviving_field_retreat_draw_and_partial_cargo_preserve_original_home_and_escrow(low, damage):
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, did, mid, tid, due = battle_setup(operator, attacker, defender,
            losing='attacker', trade=True, trade_quantity=50000, interceptor_count=20 if damage else 1)
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            catalog = world_catalog(db, world)
            for role, identifier in [('attacker', cid), ('defender', did)]:
                if low not in {role, 'both'}:
                    continue
                city = db.get(City, identifier)
                state = load_state(db, world, city, catalog)
                # Scenario boundary only: damage cases START above retreat and
                # must actually fight before native casualties reduce morale.
                state.morale = 300 if damage else 0
                save_state(db, world, city, catalog, state, Trace(), uuid4())
            before = {identifier: (db.get(Mission, identifier).plan_hash,
                tuple(db.get(Mission, identifier).plan['points'][0])) for identifier in (mid, tid)}
        at(wid, due)
        reports(wid, mid, attacker, defender)
        with sessions() as db:
            receipt = db.get(InterceptionBattle, (wid, mid))
            battle = db.get(Battle, receipt.attacker_battle_id)
            expected = {'attacker': 'defender', 'defender': 'attacker', 'both': 'draw'}[low]
            assert battle.result['winner'] == expected
            assert battle.result['reason'] == ('mutual_retreat' if low == 'both' else 'retreat')
            rounds = list(db.scalars(select(BattleRound).where(
                BattleRound.world_id == wid, BattleRound.battle_id == battle.id).order_by(BattleRound.sequence)))
            if damage:
                assert rounds
                threshold = battle.snapshot['military']['combat']['retreat_morale']
                for role in ('attacker', 'defender'):
                    assert battle.snapshot[role]['morale'] >= threshold
                    if low in {role, 'both'}:
                        assert rounds[-1].payload[f'{role}_morale'] < threshold
                        assert any(round.payload[f'{role}_losses'] for round in rounds)
            else:
                assert not rounds
            order = db.scalar(select(MarketOrder).where(MarketOrder.mission_id == tid))
            interceptor, convoy = db.get(Mission, mid), db.get(Mission, tid)
            assert all(db.scalar(select(func.sum(UnitStack.count)).where(UnitStack.army_id == trip.army_id)) > 0
                for trip in (interceptor, convoy))
            assert interceptor.status == 'returning'
            for trip in (interceptor, convoy):
                assert trip.plan_hash == before[trip.id][0]
                if trip.status == 'returning':
                    assert decode(trip).points[-1] == before[trip.id][1]
                    assert trip.recall_requested_us is None
            if low == 'attacker':
                assert convoy.status == 'outbound' and not convoy.return_plan
                assert not receipt.loot and convoy.loot == {'steel': 50000}
                assert order.phase != 'settled'
            else:
                assert convoy.status == 'returning' and convoy.return_plan
                assert order.phase == 'settled' and order.delivered_milli == order.seller_credits_milli == 0
                assert order.buyer_refund_milli == order.payment_milli
                if low == 'defender':
                    taken = receipt.loot['steel']
                    assert 0 < taken <= 50000
                    if not damage:
                        assert taken < 50000
                    assert convoy.loot.get('steel', 0) + taken == 50000
                    stock = stock_state(interceptor, decode(interceptor))
                    assert taken*Q + sum(interceptor.supplies.values()) <= stock.cargo_milli*Q
                    assert db.scalar(select(func.count()).select_from(Ledger).where(
                        Ledger.world_id == wid, Ledger.reason == 'interception_loot')) == 0
                else:
                    assert not receipt.loot and convoy.loot == {'steel': 50000}
        if low == 'attacker':
            response = command(defender, f'/{wid}/missions/{tid}/recall', {})
            assert response.status_code == 200, response.text
        complete(wid, mid)
        complete(wid, tid)
        at(wid, due + 10_000_000_000)
        with sessions() as db:
            assert all(db.get(Mission, identifier).status == 'completed' for identifier in (mid, tid))
            returned = [db.get(Mission, identifier) for identifier in (mid, tid)]
            assert sum(trip.delivered.get('steel', 0)
                + stock_state(trip, decode(trip)).abandoned.get('steel', 0) for trip in returned) == 50000*Q
            order = db.scalar(select(MarketOrder).where(MarketOrder.mission_id == tid))
            assert order.phase == 'settled' and order.buyer_refund_milli == order.payment_milli
            assert order.seller_credits_milli == order.delivered_milli == 0
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 2
            assert db.scalar(select(func.count()).select_from(InterceptionBattle).where(InterceptionBattle.world_id == wid)) == 1
