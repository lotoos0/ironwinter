"""Three ordinary players. Internal catalog, seed, clock and meeting oracle only."""
from contextlib import ExitStack
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import Ledger
from app.combat.models import Battle
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.escort_defense import present
from app.diplomacy.interception_battles import FieldParticipant, InterceptionBattle
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.market.models import MarketOrder
from app.military.models import Army, UnitLedger
from app.worlds.models import Membership, World, WorldClock
from tests.test_city import command, player
from tests.test_city_attack_progression import new_worker_at, owned_army
from tests.test_city_attacks import at
from tests.test_escort_progression import deploy
from tests.test_interception_paid_air import finish
from tests.test_market_api import buy, offer
from tests.test_rail_intercity import build, finish_job, fund, priorities
from tests.test_reinforcement_paid_combat import scout
from tests.test_relations_api import act, setup


def train(client, wid, cid, count):
    build(client, wid, 0, 'generator')
    priorities(client, wid)
    for plot, kind in [(1, 'command_center'), (2, 'coal_mine'), (3, 'greenhouse'), (4, 'barracks')]:
        build(client, wid, plot, kind)
    if count == 1:
        build(client, wid, 5, 'trading_post')
    priorities(client, wid, industry=True)
    response = command(client, f'/{wid}/military/recruit',
                       {'plot': 4, 'unit': 'frost_riflemen', 'count': count})
    assert response.status_code == 200, response.text
    finish_job(wid, UUID(response.json()['result']['job_id']))
    priorities(client, wid)
    with sessions() as db:
        return db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == cid, Army.kind == 'garrison'))


@pytest.mark.parametrize('waiting,speed,factions', [
    pytest.param(False, 1, ('foundry',) * 3, id='arrival-x1'),
    pytest.param(True, 1, ('foundry',) * 3, id='waiting-x1'),
    pytest.param(False, 5, ('black_oil', 'foundry', 'eternal_flame'), id='arrival-x5'),
    pytest.param(True, 10, ('black_oil', 'iron_rail', 'eternal_flame'), id='waiting-x10'),
])
def test_paid_interception_of_an_independently_escorted_delivery(waiting, speed, factions):
    data = load_catalog('interception-1').model_dump(exclude_unset=True)
    data['version'] = 'escort-combat-progression'
    data['escort'] = {'algorithm': 'escort-1', 'maximum_active_grants': 16}
    with player(admin=True) as operator, player() as seller, player() as buyer, player() as rival, ExitStack() as trips:
        with patch('app.worlds.service.load_catalog', return_value=Catalog.model_validate(data)), patch(
                'app.worlds.service.secrets.randbits', return_value=9157):
            wid, (sid, bid, rid) = setup(
                operator, seller, buyer, rival, ruleset='interception-1', speed=speed, factions=factions)
        carrier = owned_army(seller, wid, train(seller, wid, sid, 1), 1, 'Trade patrol')
        guard = owned_army(buyer, wid, train(buyer, wid, bid, 1), 1, 'Buyer escort')
        garrison = train(rival, wid, rid, 9)
        observer = owned_army(rival, wid, garrison, 1, 'Observer')
        attacker = owned_army(rival, wid, garrison, 8, 'Field patrol')
        for client in (seller, buyer, rival):
            fund(client, wid, {'food': 10000})
        with sessions() as db:
            assert db.get(WorldClock, wid).speed == speed
            positions = [db.get(CityPosition, (wid, cid)) for cid in (sid, bid, rid)]
            assert tuple(db.get(Membership, (wid, p.account_id)).faction for p in positions) == factions
            home, destination, enemy = [(p.x, p.y) for p in positions]
        finish(wid, scout(seller, wid, carrier, destination))
        for client, army in [(seller, carrier), (buyer, guard)]:
            finish(wid, scout(client, wid, army, enemy))
            assert act(client, wid, rid, 'declare_war', 0).status_code == 200
        sight = scout(rival, wid, observer, home)
        trips.callback(finish, wid, sight)
        with sessions() as db:
            patrol = db.get(Mission, sight)
            route = decode(patrol)
            now = patrol.started_us + sum(route.durations_us[:route.turn_index])
        at(wid, now)
        order = buy(buyer, wid, offer(seller, wid, 1000), 1000)
        sent = command(seller, f'/{wid}/market/dispatch', {'order_id': str(order), 'army_id': carrier})
        assert sent.status_code == 200, sent.text
        convoy = UUID(sent.json()['result']['mission_id'])
        trips.callback(finish, wid, convoy)
        escort, meeting = deploy(wid, seller, buyer, bid, UUID(guard), convoy)
        trips.callback(finish, wid, escort)
        # A waiting patrol can hit the carrier before the slower escort catches
        # up. A later departure to a different tile meets both formations.
        if not waiting:
            # The mixed-faction run reaches this route under different travel
            # conditions. Leave enough time for the guard to enter tile 12.
            now += 95_000_000 if speed == 5 else 50_000_000
            at(wid, now)
        seen = rival.get(f'/api/v1/worlds/{wid}/formations', params={
            'x': home[0], 'y': home[1], 'width': 8, 'height': 8})
        assert seen.status_code == 200 and any(row['mission_id'] == str(convoy)
            for row in seen.json()['contacts']), seen.text
        with sessions() as db:
            route = decode(db.get(Mission, convoy))
            step = 14 if waiting else 12
            x, y = route.points[step]
            arrival = db.get(Mission, convoy).started_us + sum(route.durations_us[:step])
            assert meeting < arrival and route.turn_index > step
        params = {'army_id': attacker, 'target_mission_id': str(convoy), 'x': x, 'y': y, 'patrol_seconds': 3600}
        quote = rival.get(f'/api/v1/worlds/{wid}/missions/interception-quote', params=params)
        assert quote.status_code == 200, quote.text
        plan = quote.json()
        patrol_at = now + plan['outward_us']
        encounter = max(arrival, patrol_at)
        assert (patrol_at < arrival) == waiting
        assert encounter < min(arrival + route.durations_us[step], patrol_at + 3600_000_000)
        key = uuid4()
        body = {**params, 'expected_revision': plan['world_revision'],
                'expected_pair_revision': plan['pair_revision'], 'confirm_losses': True}
        path = f'/{wid}/missions/interception'
        attack = command(rival, path, body, key)
        assert attack.status_code == 200, attack.text
        iid = UUID(attack.json()['result']['mission_id'])
        trips.callback(finish, wid, iid)
        at(wid, encounter - 1)
        with sessions() as db:
            trip = db.get(Mission, convoy)
            assert trip.loot == {'steel': 1000}
            support = present(db, db.get(World, wid), trip, encounter - 1)
            if not waiting:
                assert [m.id for _, m in support] == [escort]
            else:
                assert db.get(Mission, escort).due_us > encounter
                assert db.get(Mission, iid).step == decode(db.get(Mission, iid)).turn_index
        new_worker_at(wid, encounter)
        assert command(rival, path, body, key).json() == attack.json()
        with sessions() as db:
            receipt = db.get(InterceptionBattle, (wid, iid))
            assert receipt and receipt.settled_us == encounter and receipt.loot == {'steel': 1000}
            rows = db.execute(select(Battle.city_id, Battle.id, FieldParticipant.escort_id).join(
                FieldParticipant, FieldParticipant.battle_id == Battle.id).where(
                    FieldParticipant.world_id == wid, FieldParticipant.mission_id == iid)).all()
            if waiting:
                assert not rows
                rows = [(sid, receipt.defender_battle_id, None), (rid, receipt.attacker_battle_id, None)]
            else:
                assert len(rows) == 3 and {cid for cid, _, _ in rows} == {sid, bid, rid}
                assert {cid for cid, _, eid in rows if eid == escort} == {bid}
            trade = db.get(MarketOrder, order)
            assert trade.phase == 'settled' and trade.buyer_refund_milli == trade.payment_milli == 750
            assert not trade.delivered_milli and not trade.seller_credits_milli
            assert db.scalar(select(func.sum(UnitLedger.delta)).where(
                UnitLedger.world_id == wid, UnitLedger.reason == 'recruitment')) == 11
            for ledger in (Ledger, UnitLedger):
                assert not db.scalar(select(ledger.reason).where(ledger.world_id == wid,
                    ledger.reason.like('%fixture%') | ledger.reason.like('admin%')))
        for cid, client in [(sid, seller), (bid, buyer), (rid, rival)]:
            for owner, report, _ in rows:
                url = f'/api/v1/worlds/{wid}/reports/{report}'
                detail, replay = client.get(url), client.get(url + '/replay')
                if owner == cid:
                    assert detail.status_code == 200 and replay.json()['matches']
                else:
                    assert detail.status_code == replay.status_code == 404
        trips.close()
        for expected in [750, 0]:
            claim = command(buyer, f'/{wid}/market/orders/claim', {'order_id': str(order)})
            assert claim.json()['result']['claimed_milli'] == expected
