"""Three ordinary players. Internal catalog, seed, clock and meeting oracle only."""
from contextlib import ExitStack
from typing import NamedTuple
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import Ledger
from app.combat.models import Battle
from app.content import load_catalog
from app.database import sessions
from app.diplomacy.escort_defense import present
from app.diplomacy.interception_battles import FieldParticipant, InterceptionBattle
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition, Observation
from app.market.models import MarketOrder
from app.military.models import Army, UnitLedger
from app.worlds.models import Membership, World, WorldClock
from tests.test_alliance_service import alliance_catalog
from tests.test_city import admin_command, command, player
from tests.test_city_attack_progression import new_worker_at, owned_army
from tests.test_city_attacks import at
from tests.test_escort_progression import deploy
from tests.test_interception_paid_air import finish
from tests.test_market_api import buy, offer
from tests.test_rail_intercity import build, finish_job, fund, priorities
from tests.test_reinforcement_paid_combat import scout
from tests.test_relations_api import act, join_parties, listing, setup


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
    delivery(waiting, speed, factions)


@pytest.mark.parametrize('depart', [False, True], ids=['remain-allied', 'leave-before-contact'])
def test_paid_scout_report_and_mid_patrol_alliance(depart):
    delivery(False, 1, ('foundry', 'iron_rail', 'black_oil'), join=True, depart=depart)


def join_and_share(wid, seller, rival, rid, sid, bid, destination, revision):
    peace = act(seller, wid, rid, 'propose', revision, relation='neutral')
    assert peace.status_code == 200, peace.text
    pid = peace.json()['result']['relation']['proposal']['id']
    assert act(rival, wid, sid, 'accept', revision + 1, proposal_id=pid).status_code == 200
    path = f'/{wid}/alliances'
    url = '/api/v1/worlds' + path
    created = command(seller, path, {'name': 'Northern Freight'})
    assert created.status_code == 200, created.text
    aid = created.json()['result']['alliance_id']
    invite = command(seller, path + '/actions', {'alliance_id': aid, 'expected_alliance_revision': 1,
        'action': 'invite', 'target_id': str(rid)})
    assert invite.status_code == 200, invite.text
    offer, = rival.get(url).json()['incoming']
    accepted = command(rival, path + '/actions', {'alliance_id': aid, 'expected_alliance_revision': 2,
        'action': 'accept', 'invitation_id': offer['invitation_id']})
    assert accepted.status_code == 200, accepted.text
    assert listing(rival, wid, bid).status_code == 404
    shared = command(seller, path + '/intel/share', {'alliance_id': aid, 'recipient_id': str(rid),
        'expected_alliance_revision': 3, 'expected_report_revision': 0, 'x': destination[0], 'y': destination[1]})
    assert shared.status_code == 200, shared.text
    report, = rival.get(url).json()['roster']['reports']
    assert report['city_name'] == 'Treaty Receiver' and 0 < report['observed_us'] < report['shared_us']
    assert listing(rival, wid, bid).status_code == 404
    assert act(rival, wid, bid, 'declare_war', 0).status_code == 404
    with sessions() as db:
        receiver = db.get_one(CityPosition, (wid, rid)).account_id
        assert db.get(Observation, (wid, receiver, *destination)) is None
    return aid


class Encounter(NamedTuple):
    convoy: UUID
    escort: UUID
    interceptor: UUID
    order: UUID
    encounter_us: int
    body: dict
    key: UUID
    receipt: dict
    attacker: str
    destination: tuple[int, int]


def stage_interception(wid, cities, seller, buyer, rival, *, waiting=False, speed=1,
                       factions=('foundry',) * 3, join=False, trips=None):
    sid, bid, rid = cities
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
    if join:
        assert listing(seller, wid, bid).status_code == 404
        assert listing(seller, wid, rid).status_code == 404
    finish(wid, scout(seller, wid, carrier, destination))
    for client, army in [(seller, carrier), (buyer, guard)]:
        if join and client is buyer:
            # Keep the buyer unknown to the interceptor until the report arrives.
            continue
        finish(wid, scout(client, wid, army, enemy))
        assert act(client, wid, rid, 'declare_war', 0).status_code == 200
    sight = scout(rival, wid, observer, home)
    if trips is not None:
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
    if trips is not None:
        trips.callback(finish, wid, convoy)
    escort, meeting = deploy(wid, seller, buyer, bid, UUID(guard), convoy)
    if trips is not None:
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
    if trips is not None:
        trips.callback(finish, wid, iid)
    return Encounter(convoy, escort, iid, order, encounter, body, key, attack.json(), attacker, destination)


@pytest.mark.parametrize('waiting,speed,factions', [
    pytest.param(False, 1, ('foundry', 'iron_rail', 'black_oil'), id='arrival-x1'),
    pytest.param(False, 5, ('black_oil', 'foundry', 'eternal_flame'), id='arrival-x5'),
    pytest.param(True, 10, ('black_oil', 'iron_rail', 'eternal_flame'), id='waiting-x10'),
])
def test_development_alliance_preview_paid_interception(waiting, speed, factions):
    delivery(waiting, speed, factions, preview=True)


def delivery(waiting, speed, factions, *, join=False, depart=False, preview=False):
    with player(admin=True) as operator, ExitStack() as clients, ExitStack() as trips:
        seller, buyer, rival = [clients.enter_context(player(admin=preview)) for _ in range(3)]
        if preview:
            created = admin_command(operator, '/worlds', dict(
                name='Alliance convoy', mode='development', ruleset='alliance-1', seed='9157',
                speed=speed, manual_clock=True, season_days=90, reason='Verify paid convoy interception'))
            assert created.status_code == 201, created.text
            wid = UUID(created.json()['world_id'])
            sid, bid, rid = join_parties(wid, seller, buyer, rival, factions)
        else:
            source = alliance_catalog() if join else patch(
                'app.worlds.service.load_catalog', return_value=load_catalog('support-1'))
            with source, patch('app.worlds.service.secrets.randbits', return_value=9157):
                wid, (sid, bid, rid) = setup(
                    operator, seller, buyer, rival, ruleset='interception-1', speed=speed, factions=factions)
        convoy, escort, iid, order, encounter, body, key, attack, attacker, destination = stage_interception(
            wid, (sid, bid, rid), seller, buyer, rival, waiting=waiting, speed=speed,
            factions=factions, join=join, trips=trips)
        path = f'/{wid}/missions/interception'
        if join:
            aid = join_and_share(wid, seller, rival, rid, sid, bid, destination, body['expected_pair_revision'] + 1)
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
        if depart:
            left = command(rival, f'/{wid}/alliances/actions', {'alliance_id': aid,
                'expected_alliance_revision': 3, 'action': 'leave'})
            assert left.status_code == 200, left.text
            assert seller.get(f'/api/v1/worlds/{wid}/alliances').json()['roster']['reports'] == []
        if join:
            assert listing(seller, wid, rid).json()[0]['relation'] == 'neutral'
        new_worker_at(wid, encounter)
        assert command(rival, path, body, key).json() == attack
        if join and not depart:
            with sessions() as db:
                assert db.get_one(Mission, iid).outcome == 'interception_blocked'
                assert db.get_one(Mission, convoy).loot == {'steel': 1000}
                assert db.get(InterceptionBattle, (wid, iid)) is None
                assert not db.scalar(select(Battle.id).where(Battle.world_id == wid))
            trips.close()
            with sessions() as db:
                trade = db.get_one(MarketOrder, order)
                assert trade.phase == 'settled' and trade.delivered_milli == 1000
                assert trade.seller_credits_milli == 750 and trade.buyer_refund_milli == 0
                assert db.get_one(Army, UUID(attacker)).status == 'stationed'
            for expected in [750, 0]:
                claim = command(seller, f'/{wid}/market/orders/claim', {'order_id': str(order)})
                assert claim.json()['result']['claimed_milli'] == expected
            return
        with sessions() as db:
            receipt = db.get(InterceptionBattle, (wid, iid))
            assert receipt and receipt.settled_us == encounter and receipt.loot == {'steel': 1000}
            rows = db.execute(select(Battle.city_id, Battle.id, FieldParticipant.escort_id).join(
                FieldParticipant, FieldParticipant.battle_id == Battle.id).where(
                    FieldParticipant.world_id == wid, FieldParticipant.mission_id == iid)).all()
            if waiting or depart:
                # The buyer in the alliance scenarios never declared war and
                # remains protected even while physically present.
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
