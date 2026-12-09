"""Actual PvP transport/settlement with explicit force/dispatch-sight fixtures.

No battle outcomes, casualty numbers or carried loot are mocked. These boundary
tests are not normal paid army/scouting or full PvP acceptance evidence.
"""
import subprocess
import sys
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.cities.models import City, Ledger
from app.combat.models import Battle
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.attack_models import CityAttack
from app.diplomacy.models import RelationEvent
from app.diplomacy.protection_models import BattleRecovery
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import replan_city
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.main import app
from app.military.models import Army, UnitLedger, UnitStack
from app.security import origin
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from app.worker import process_world
from tests.test_city import command, player
from tests.test_rail_intercity import finish
from tests.test_relations_api import act, discover, setup


def prepared(operator, attacker, defender, third=None, *, cap=16, speed=1):
    catalog = load_catalog('city-combat-1')
    if cap != 16:
        data = catalog.model_dump(exclude_unset=True)
        data['city_combat']['maximum_active_orders'] = cap
        catalog = Catalog.model_validate(data)
    override = patch('app.worlds.service.load_catalog', return_value=catalog) if cap != 16 else nullcontext()
    with override, \
            patch('app.worlds.service.secrets.randbits', return_value=46):
        wid, ids = setup(operator, attacker, defender, third, ruleset='city-combat-1', speed=speed)
    a, d = ids[:2]
    discover(wid, attacker, d)
    discover(wid, defender, a)
    # Actual political forfeiture, then actual bilateral peace. The defender
    # becomes unprotected without altering its anchor or waiting out the clock.
    assert act(defender, wid, a, 'declare_war', 0).status_code == 200
    offer = act(attacker, wid, d, 'propose', 1, relation='neutral')
    assert offer.status_code == 200, offer.text
    pid = offer.json()['result']['relation']['proposal']['id']
    assert act(defender, wid, a, 'accept', 2, proposal_id=pid).status_code == 200
    formed = command(attacker, f'/{wid}/armies', {'name': 'City attack boundary force'})
    assert formed.status_code == 200, formed.text
    aid = UUID(formed.json()['result']['army_id'])
    with sessions.begin() as db:
        world = db.scalar(select(World).where(World.id == wid).with_for_update())
        for cid, army_id, count in [(a, aid, 100), (d, None, 20)]:
            city = db.get(City, cid)
            city.population, city.workforce = 500, 300
            if army_id is None:
                army_id = db.scalar(select(Army.id).where(Army.world_id == wid,
                    Army.city_id == cid, Army.kind == 'garrison'))
            db.add(UnitStack(world_id=wid, army_id=army_id, unit='frost_riflemen', count=count, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=army_id, unit='frost_riflemen', delta=count,
                reason='pvp_strength_fixture', correlation_id=uuid4(), game_us=0))
            replan_city(db, world, city, world_catalog(db, world))
    return wid, a, d, aid


def at(wid, timestamp):
    with sessions.begin() as db:
        db.get(WorldClock, wid).game_us = timestamp
    for _ in range(16):
        process_world(wid)


def send(client, wid, army, target, *, revision=3, key=None):
    return command(client, f'/{wid}/missions/city-attack', {'army_id': str(army),
        'target_city_id': str(target), 'expected_pair_revision': revision, 'confirm_losses': True}, key)


def test_actual_two_city_battle_recovery_private_replays_and_physical_loot_return_once():
    with player(admin=True) as operator, player() as attacker, player() as defender, player() as third:
        wid, a, d, aid = prepared(operator, attacker, defender, third)
        city = attacker.get(f'/api/v1/worlds/{wid}/city').json()
        assert city['city_combat_available'] and city['city_combat_rules'] == load_catalog('city-combat-1').city_combat.model_dump()
        key = uuid4()
        with patch('app.diplomacy.attacks.visible_at', return_value=True):
            quote = attacker.get(f'/api/v1/worlds/{wid}/missions/city-attack-quote',
                params={'army_id': str(aid), 'target_city_id': str(d)})
            assert quote.status_code == 200, quote.text
            assert quote.json()['pair_revision'] == 3
            sent = send(attacker, wid, aid, d, key=key)
            assert sent.status_code == 200, sent.text
            assert send(attacker, wid, aid, d, key=key).json() == sent.json()
        mid = UUID(sent.json()['result']['mission_id'])
        protection = f'/api/v1/worlds/{wid}/diplomacy/protection'
        assert attacker.get(protection).json()['forfeited_us'] == 0
        assert attacker.get(protection).json()['kind'] is None
        with sessions() as db:
            owners = {identifier: db.get(City, identifier).account_id for identifier in [a, d]}
            mission = db.get(Mission, mid)
            arrival = mission.started_us+sum(decode(mission).durations_us[:decode(mission).turn_index])
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
        at(wid, arrival-1)
        with sessions() as db:
            assert db.get(CityAttack, (wid, mid)).settled_us is None
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
        with sessions.begin() as db:
            db.get(WorldClock, wid).game_us = arrival
        subprocess.run([sys.executable, '-c', f"from uuid import UUID; from app.worker import process_world; "
            f"[process_world(UUID('{wid}')) for _ in range(16)]"], check=True, timeout=60)
        with sessions() as db:
            order, mission = db.get(CityAttack, (wid, mid)), db.get(Mission, mid)
            assert order.outcome == 'battle' and order.settled_us == arrival
            abid, dbid = order.attacker_battle_id, order.defender_battle_id
            assert abid != dbid and mission.battle_id == abid
            assert db.get(Battle, abid).result['winner'] == 'attacker'
            assert db.get(Battle, dbid).result == db.get(Battle, abid).result
            receipt = db.get(BattleRecovery, (wid, dbid))
            assert receipt and receipt.lost_manpower >= 10
            assert {identifier: db.get(City, identifier).account_id for identifier in [a, d]} == owners
            carried = dict(mission.loot)
            assert carried
            losses = dict(db.execute(select(Ledger.resource, func.sum(Ledger.delta)).where(
                Ledger.world_id == wid, Ledger.correlation_id == mid, Ledger.reason == 'pvp_city_loss')
                .group_by(Ledger.resource)).all())
            assert losses == {resource: -amount for resource, amount in carried.items()}
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'city_attack_loot')) == 0
        assert defender.get(protection).json()['kind'] == 'recovery'
        assert defender.get(protection).json()['remaining_real_us'] == 24*3600*1000000
        for client, own, foreign in [(attacker, abid, dbid), (defender, dbid, abid)]:
            assert client.get(f'/api/v1/worlds/{wid}/reports/{own}').json()['field_encounter'] is False
            assert client.get(f'/api/v1/worlds/{wid}/reports/{own}/replay').json()['matches']
            assert client.get(f'/api/v1/worlds/{wid}/reports/{foreign}').status_code == 404
            assert third.get(f'/api/v1/worlds/{wid}/reports/{own}').status_code == 404
        incoming = defender.get(f'/api/v1/worlds/{wid}/city-attacks?direction=incoming').json()
        assert len(incoming) == 1 and incoming[0]['battle_id'] == str(dbid)
        assert set(incoming[0]) == {'mission_id', 'other_city_id', 'other_city_name', 'issued_us',
            'scheduled_arrival_us', 'outcome', 'battle_id'}
        assert third.get(f'/api/v1/worlds/{wid}/city-attacks?direction=incoming').json() == []
        finish(wid, mid)
        at(wid, db_time(wid))
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status == 'completed' and db.get(Army, aid).status == 'stationed'
            assert mission.delivered == {resource: amount*Q for resource, amount in carried.items()}
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 2
            assert db.scalar(select(func.count()).select_from(BattleRecovery).where(BattleRecovery.world_id == wid)) == 1
            credited = dict(db.execute(select(Ledger.resource, func.sum(Ledger.delta)).where(
                Ledger.world_id == wid, Ledger.correlation_id == mid, Ledger.reason == 'city_attack_loot')
                .group_by(Ledger.resource)).all())
            assert credited == carried


def db_time(wid):
    with sessions() as db:
        return db.get(WorldClock, wid).game_us


def test_current_scout_sight_is_required_and_remembered_intelligence_is_not_a_lease():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, d, aid = prepared(operator, attacker, defender)
        url = f'/api/v1/worlds/{wid}/missions/city-attack-quote'
        params = {'army_id': str(aid), 'target_city_id': str(d)}
        assert attacker.get(url, params=params).status_code == 404
        scout = command(attacker, f'/{wid}/armies', {'name': 'Actual sight patrol'}).json()['result']['army_id']
        assert command(attacker, f'/{wid}/armies/transfer', {'source_id': str(aid), 'target_id': scout,
            'unit': 'frost_riflemen', 'count': 1}).status_code == 200
        with sessions() as db:
            position = db.get(CityPosition, (wid, d))
            point = {'x': position.x, 'y': position.y}
        sent = command(attacker, f'/{wid}/missions/scout', {'army_id': scout, **point})
        assert sent.status_code == 200, sent.text
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            mission = db.get(Mission, mid)
            arrival = mission.started_us+sum(decode(mission).durations_us[:decode(mission).turn_index])
        at(wid, arrival)
        quote = attacker.get(url, params=params)
        assert quote.status_code == 200, quote.text
        assert quote.json()['target_city_id'] == str(d)
        finish(wid, mid)
        assert attacker.get(url, params=params).status_code == 404


@pytest.mark.parametrize('recall', [False, True])
def test_pact_at_arrival_or_physical_recall_prevents_battle_without_undoing_accepted_hostility(recall):
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, a, d, aid = prepared(operator, attacker, defender)
        with patch('app.diplomacy.attacks.visible_at', return_value=True):
            sent = send(attacker, wid, aid, d)
        assert sent.status_code == 200, sent.text
        mid = UUID(sent.json()['result']['mission_id'])
        if recall:
            assert command(attacker, f'/{wid}/missions/{mid}/recall', {}).status_code == 200
        else:
            proposed = act(attacker, wid, d, 'propose', 4, relation='non_aggression')
            assert proposed.status_code == 200, proposed.text
            pid = proposed.json()['result']['relation']['proposal']['id']
            assert act(defender, wid, a, 'accept', 5, proposal_id=pid).status_code == 200
        finish(wid, mid)
        with sessions() as db:
            order, mission = db.get(CityAttack, (wid, mid)), db.get(Mission, mid)
            assert order.outcome == ('recalled' if recall else 'blocked')
            assert mission.status == 'completed' and db.get(Army, aid).status == 'stationed'
            assert order.attacker_battle_id is order.defender_battle_id is None
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'pvp_city_loss')) == 0
        assert attacker.get(f'/api/v1/worlds/{wid}/diplomacy/protection').json()['forfeited_us'] == 0


def test_same_time_second_arrival_obeys_recovery_earned_by_the_first_actual_battle():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, a, d, aid = prepared(operator, attacker, defender)
        second = command(attacker, f'/{wid}/armies', {'name': 'Second city attack'}).json()['result']['army_id']
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            db.add(UnitStack(world_id=wid, army_id=UUID(second), unit='frost_riflemen', count=100, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=UUID(second), unit='frost_riflemen', delta=100,
                reason='pvp_strength_fixture', correlation_id=uuid4(), game_us=0))
            replan_city(db, world, db.get(City, a), world_catalog(db, world))
        with patch('app.diplomacy.attacks.visible_at', return_value=True):
            first = send(attacker, wid, aid, d)
            another = send(attacker, wid, UUID(second), d, revision=4)
        assert first.status_code == another.status_code == 200, (first.text, another.text)
        mids = [UUID(result.json()['result']['mission_id']) for result in [first, another]]
        with sessions() as db:
            arrivals = [sum(decode(db.get(Mission, mid)).durations_us[:decode(db.get(Mission, mid)).turn_index]) for mid in mids]
            assert arrivals[0] == arrivals[1]
        at(wid, arrivals[0])
        with sessions() as db:
            outcomes = sorted(db.get(CityAttack, (wid, mid)).outcome for mid in mids)
            assert outcomes == ['battle', 'blocked']
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 2
            assert db.scalar(select(func.count()).select_from(BattleRecovery).where(BattleRecovery.world_id == wid)) == 1


def test_post_dispatch_interruption_rolls_back_supplies_order_and_forfeiture_before_exact_retry():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, d, aid = prepared(operator, attacker, defender)
        key = uuid4()
        with patch('app.diplomacy.attacks.visible_at', return_value=True):
            with pytest.raises(RuntimeError, match='Dispatch interruption'), \
                    patch('app.diplomacy.attacks.notify', side_effect=RuntimeError('Dispatch interruption')):
                send(attacker, wid, aid, d, key=key)
            with sessions() as db:
                assert db.get(Army, aid).status == 'stationed'
                assert db.scalar(select(func.count()).select_from(CityAttack).where(CityAttack.world_id == wid)) == 0
                assert db.scalar(select(func.count()).select_from(RelationEvent).where(RelationEvent.world_id == wid)) == 3
                assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                    Ledger.reason == 'mission_supply_reservation')) == 0
            assert attacker.get(f'/api/v1/worlds/{wid}/diplomacy/protection').json()['kind'] == 'beginner'
            sent = send(attacker, wid, aid, d, key=key)
            assert sent.status_code == 200, sent.text
            assert send(attacker, wid, aid, d, key=key).json() == sent.json()


def test_interruption_after_owned_recovery_rolls_back_both_battles_and_victim_loot_before_arrival_retry():
    from app.diplomacy.recovery_service import record
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, d, aid = prepared(operator, attacker, defender)
        with patch('app.diplomacy.attacks.visible_at', return_value=True):
            sent = send(attacker, wid, aid, d)
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            mission = db.get(Mission, mid)
            arrival = sum(decode(mission).durations_us[:decode(mission).turn_index])
        at(wid, arrival-1)
        def interrupted(*args, **kwargs):
            assert record(*args, **kwargs) is not None
            raise RuntimeError('PvP recovery interruption')
        with pytest.raises(RuntimeError, match='PvP recovery interruption'), \
                patch('app.diplomacy.recovery_service.record', side_effect=interrupted):
            at(wid, arrival)
        with sessions() as db:
            assert db.get(CityAttack, (wid, mid)).settled_us is None
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(BattleRecovery).where(BattleRecovery.world_id == wid)) == 0
            assert db.get(City, d).population == 500
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'pvp_city_loss')) == 0
        at(wid, arrival)
        with sessions() as db:
            assert db.get(CityAttack, (wid, mid)).outcome == 'battle'
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 2
            assert db.scalar(select(func.count()).select_from(BattleRecovery).where(BattleRecovery.world_id == wid)) == 1


def test_http_guards_private_target_denials_and_native_accepted_order_are_enforced():
    with player(admin=True) as operator, player() as attacker, player() as defender, player() as third:
        wid, a, d, aid = prepared(operator, attacker, defender, third)
        endpoint = f'/api/v1/worlds/{wid}/missions/city-attack'
        body = {'army_id': str(aid), 'target_city_id': str(d), 'expected_pair_revision': 3, 'confirm_losses': True}
        with TestClient(app) as anonymous:
            assert anonymous.post(endpoint, json=body, headers={'origin': origin,
                'Idempotency-Key': str(uuid4())}).status_code == 401
        assert attacker.post(endpoint, json=body, headers={'x-csrf-token': '', 'Idempotency-Key': str(uuid4())}).status_code == 403
        assert attacker.post(endpoint, json=body, headers={'origin': 'https://foreign.invalid', 'Idempotency-Key': str(uuid4())}).status_code == 403
        for field, invalid in [('confirm_losses', 1), ('confirm_losses', False), ('expected_pair_revision', True)]:
            assert command(attacker, f'/{wid}/missions/city-attack', {**body, field: invalid}).status_code == 422
        assert act(attacker, wid, d, 'hostile_dispatch', 3).status_code == 422
        with patch('app.diplomacy.attacks.visible_at', return_value=True):
            protected = third.get(f'/api/v1/worlds/{wid}/city').json()['id']
            denial = send(attacker, wid, aid, UUID(protected), revision=0)
            assert denial.status_code == 409 and denial.json()['detail'] == 'hostile_action_denied'
            assert send(attacker, wid, aid, a).status_code == 404
            assert send(attacker, wid, aid, uuid4()).status_code == 404
            assert send(attacker, wid, aid, d, revision=2).status_code == 409
            sent = send(attacker, wid, aid, d)
        assert sent.status_code == 200, sent.text
        mid = UUID(sent.json()['result']['mission_id'])
        with pytest.raises(IntegrityError), sessions.begin() as db:
            db.execute(text('UPDATE city_attacks SET settled_us=issued_us WHERE world_id=:wid'), {'wid': wid})
        for statement in ['UPDATE city_attacks SET issued_us=issued_us+1', 'DELETE FROM city_attacks']:
            with pytest.raises(DBAPIError), sessions.begin() as db:
                db.execute(text(statement+' WHERE world_id=:wid'), {'wid': wid})
        finish(wid, mid)
        with pytest.raises(DBAPIError), sessions.begin() as db:
            db.execute(text("UPDATE city_attacks SET outcome='blocked' WHERE world_id=:wid"), {'wid': wid})


def test_real_quota_native_mission_kind_cross_world_and_retained_catalog_gates():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, d, aid = prepared(operator, attacker, defender, cap=1)
        old, (_, old_target) = setup(operator, attacker, defender)
        old_city = attacker.get(f'/api/v1/worlds/{old}/city').json()
        assert old_city['city_combat_available'] is False and old_city['city_combat_rules'] is None
        assert send(attacker, old, aid, old_target, revision=0).status_code == 409
        assert admin_command_source_gate(operator).status_code == 422
        scout = command(attacker, f'/{wid}/armies', {'name': 'Native mission scope patrol'}).json()['result']['army_id']
        assert command(attacker, f'/{wid}/armies/transfer', {'source_id': str(aid), 'target_id': scout,
            'unit': 'frost_riflemen', 'count': 1}).status_code == 200
        with patch('app.diplomacy.attacks.visible_at', return_value=True):
            assert send(attacker, wid, aid, old_target).status_code == 404
            sent = send(attacker, wid, aid, d)
            assert sent.status_code == 200, sent.text
            blocked = send(attacker, wid, aid, d, revision=4)
            assert blocked.status_code == 409 and blocked.json()['detail'] == 'city_attack_capacity'
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            position = db.get(CityPosition, (wid, d))
            point = {'x': position.x, 'y': position.y}
            order = db.get(CityAttack, (wid, mid))
            values = {column.name: getattr(order, column.name) for column in CityAttack.__table__.columns}
        scouting = command(attacker, f'/{wid}/missions/scout', {'army_id': scout, **point})
        assert scouting.status_code == 200, scouting.text
        values['mission_id'] = UUID(scouting.json()['result']['mission_id'])
        # A real, correctly owned scout still cannot be forged into a hostile
        # order: the native full mission-kind FK enforces physical provenance.
        with pytest.raises(IntegrityError), sessions.begin() as db:
            db.add(CityAttack(**values))
            db.flush()


def admin_command_source_gate(operator):
    from tests.test_city import admin_command
    return admin_command(operator, '/worlds', {'name': 'Unactivated intermediate recovery source',
        'ruleset': 'recovery-1', 'reason': 'Intermediate source policy must remain gated'})


def test_concurrent_pact_acceptance_and_hostile_dispatch_serialize_without_bypassing_treaty():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, a, d, aid = prepared(operator, attacker, defender)
        proposal = act(attacker, wid, d, 'propose', 3, relation='non_aggression')
        assert proposal.status_code == 200, proposal.text
        pid = proposal.json()['result']['relation']['proposal']['id']
        with patch('app.diplomacy.attacks.visible_at', return_value=True), ThreadPoolExecutor(max_workers=2) as pool:
            attack_future = pool.submit(send, attacker, wid, aid, d, revision=4)
            pact_future = pool.submit(act, defender, wid, a, 'accept', 4, proposal_id=pid)
            attack, pact = attack_future.result(timeout=30), pact_future.result(timeout=30)
        assert sorted([attack.status_code, pact.status_code]) == [200, 409], (attack.text, pact.text)
        with sessions() as db:
            count = db.scalar(select(func.count()).select_from(CityAttack).where(CityAttack.world_id == wid))
            assert count == (1 if attack.status_code == 200 else 0)
        protected = attacker.get(f'/api/v1/worlds/{wid}/diplomacy/protection').json()
        assert protected['kind'] == ('beginner' if pact.status_code == 200 else None)
