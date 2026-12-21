"""Paid escort interception staged before the network probe resumes x1 clocks."""
from time import perf_counter

from sqlalchemy import select

from app.combat.models import Battle
from app.database import sessions
from app.diplomacy.interception_battles import FieldParticipant, InterceptionBattle
from app.exploration.missions import Mission
from app.market.models import MarketOrder
from app.military.models import UnitStack
from app.worlds.models import WorldClock
from tests.test_city import command
from tests.test_escort_paid_combat import stage_interception
from tests.test_market_api import tick
from tests.test_relations_api import join_parties


def prepare_encounter(wid, seller, buyer, rival):
    cities = join_parties(wid, seller, buyer, rival, ('foundry',) * 3)
    trip = stage_interception(wid, cities, seller, buyer, rival)
    with sessions() as db:
        remaining = trip.encounter_us - db.get_one(WorldClock, wid).game_us
    assert remaining > 45_000_000
    tick(wid, remaining // 1_000_000 - 45)
    with sessions() as db:
        assert db.get(InterceptionBattle, (wid, trip.interceptor)) is None
        assert db.get_one(Mission, trip.convoy).loot == {'steel': 1000}
    return cities, trip


def verify_encounter(wid, seller, buyer, rival, scenario):
    cities, trip = scenario
    with sessions() as db:
        receipt = db.get_one(InterceptionBattle, (wid, trip.interceptor))
        assert receipt.settled_us == trip.encounter_us and receipt.loot == {'steel': 1000}
        order = db.get_one(MarketOrder, trip.order)
        assert order.phase == 'settled' and order.buyer_refund_milli == order.payment_milli == 750
        assert not order.delivered_milli and not order.seller_credits_milli
        rows = db.execute(select(Battle, FieldParticipant.escort_id).join(
            FieldParticipant, FieldParticipant.battle_id == Battle.id).where(
                FieldParticipant.world_id == wid, FieldParticipant.mission_id == trip.interceptor)).all()
        assert len(rows) == 3 and {battle.city_id for battle, _ in rows} == set(cities)
        assert {battle.city_id for battle, escort in rows if escort == trip.escort} == {cities[1]}
        for battle, _ in rows:
            assert battle.game_us == trip.encounter_us
            stack = db.get_one(UnitStack, (wid, battle.army_id, 'frost_riflemen'))
            initial = 8 if battle.city_id == cities[2] else 1
            assert stack.count + battle.effects['units_lost'].get('frost_riflemen', 0) == initial
            assert stack.wound_milli > 0 or stack.count < initial
    retry = command(rival, f'/{wid}/missions/interception', trip.body, trip.key)
    assert retry.status_code == 200 and retry.json() == trip.receipt
    timings = {'owned replay': [], 'foreign replay': []}
    for cid, client in zip(cities, (seller, buyer, rival), strict=True):
        for battle, _ in rows:
            path = f'/api/v1/worlds/{wid}/reports/{battle.id}'
            detail = client.get(path)
            started = perf_counter()
            replay = client.get(path + '/replay')
            elapsed = (perf_counter() - started) * 1000
            if battle.city_id == cid:
                assert detail.status_code == replay.status_code == 200 and replay.json()['matches']
                timings['owned replay'].append(elapsed)
            else:
                assert detail.status_code == replay.status_code == 404
                timings['foreign replay'].append(elapsed)
    for amount in (750, 0):
        response = command(buyer, f'/{wid}/market/orders/claim', {'order_id': str(trip.order)})
        assert response.status_code == 200 and response.json()['result']['claimed_milli'] == amount
    return timings
