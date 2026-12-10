"""Actual deterministic field combat; explicit content/initial-force/geometry boundaries."""
import subprocess
import sys
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.cities.models import City, Ledger
from app.commanders.custody_models import CommanderCapture
from app.commanders.models import Commander
from app.combat.models import Battle
from app.combat.recording import record_battle
from app.database import sessions
from app.diplomacy.interception_battles import InterceptionBattle
from app.diplomacy.interception_dispatch import dispatch
from app.diplomacy.patrol_models import InterceptionPatrol
from app.diplomacy.protection_models import BattleRecovery
from app.exploration.geography import region
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import stock_state
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.recall import turn_home
from app.market.models import MarketOrder
from app.market.persistence import claim_payment
from app.military.models import Army
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_city_attack_progression import owned_army
from tests.test_interception_dispatch import acquire_equipped, setup
from tests.test_interception_runtime import complete


def battle_setup(operator, attacker, defender, *, losing='defender', commander=False, trade=False,
                 trade_quantity=1000, interceptor_count=1):
    wid, cid, did, actor, body = setup(operator, attacker, defender,
        target_count=20 if losing == 'attacker' else 1,
        target_commander=commander and losing == 'defender', target_trade=trade, trade_quantity=trade_quantity)
    if losing == 'attacker':
        body = body.model_copy(update={'army_id': UUID(owned_army(attacker, wid, body.army_id,
            interceptor_count, 'Small field interceptor'))})
        if commander:
            commander_id = acquire_equipped(attacker, wid, cid)
            assigned = command(attacker, f'/{wid}/commanders/change', {'commander_id': commander_id,
                'action': 'assign', 'role': 'army', 'target_id': str(body.army_id)})
            assert assigned.status_code == 200, assigned.text
    with sessions.begin() as db:
        target = db.get(Mission, body.target_mission_id)
        plan = decode(target)
        point = plan.points[2]
        pos = db.get(CityPosition, (wid, cid))
        pos.x, pos.y = point[0], point[1]+1
        db.get(City, cid).region = region((pos.x, pos.y))
        result = dispatch(db, db.get(World, wid), actor, uuid4(), body.model_copy(update={
            'x': point[0], 'y': point[1], 'patrol_seconds': 3600}))
        mid = UUID(result.result['mission_id'])
        arrival, due = db.get(Mission, mid).due_us, sum(plan.durations_us[:2])
        assert arrival < due < arrival+3600000000
    at(wid, arrival)
    return wid, cid, did, mid, body.target_mission_id, due


def reports(wid, mid, attacker, defender):
    with sessions() as db:
        receipt = db.get(InterceptionBattle, (wid, mid))
        assert receipt is not None
        abid, dbid = receipt.attacker_battle_id, receipt.defender_battle_id
        a, d = db.get(Battle, abid), db.get(Battle, dbid)
        assert a.kind == d.kind == 'pvp' and a.result == d.result
        assert a.snapshot['army_kind'] == d.snapshot['army_kind'] == 'field'
        assert db.get(InterceptionPatrol, (wid, mid)).outcome == 'battle'
        assert not a.effects['buildings'] and not d.effects['buildings']
        assert db.scalar(select(func.count()).select_from(BattleRecovery).where(BattleRecovery.world_id == wid)) == 0
    for client, own, foreign in [(attacker, abid, dbid), (defender, dbid, abid)]:
        detail = client.get(f'/api/v1/worlds/{wid}/reports/{own}')
        assert detail.status_code == 200 and detail.json()['field_encounter'] is True
        assert client.get(f'/api/v1/worlds/{wid}/reports/{own}/replay').json()['matches']
        assert client.get(f'/api/v1/worlds/{wid}/reports/{foreign}').status_code == 404
    return abid, dbid


@pytest.mark.parametrize('losing', ['attacker', 'defender'])
def test_actual_field_annihilation_captures_correct_commander_with_private_reports_and_real_ransom(losing):
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, did, mid, tid, due = battle_setup(operator, attacker, defender, losing=losing, commander=True)
        owner, captor = (attacker, defender) if losing == 'attacker' else (defender, attacker)
        with sessions() as db:
            commander = db.scalar(select(Commander).where(Commander.world_id == wid))
            commander_id, identity = commander.id, (commander.account_id, dict(commander.base_attributes), dict(commander.equipment))
            assert commander.equipment
            target_hash = db.get(Mission, tid).plan_hash
        at(wid, due)
        reports(wid, mid, attacker, defender)
        with sessions() as db:
            receipt = db.get(InterceptionBattle, (wid, mid))
            capture = db.scalar(select(CommanderCapture).where(CommanderCapture.world_id == wid))
            assert capture is not None and capture.commander_id == commander_id
            assert capture.mission_id is None and capture.interception_mission_id == mid
            assert capture.city_id == (cid if losing == 'attacker' else did)
            assert capture.captor_city_id == (did if losing == 'attacker' else cid)
            assert capture.captured_us == due and capture.release_due_us-due == 24*3600000000
            assert capture.losing_battle_id == (receipt.attacker_battle_id if losing == 'attacker' else receipt.defender_battle_id)
            commander = db.get(Commander, commander_id)
            assert commander.condition == 'captured' and commander.role is None and commander.army_id is None
            assert (commander.account_id, commander.base_attributes, commander.equipment) == identity
            assert db.get(Mission, tid).plan_hash == target_hash
            capture_id, price = capture.id, capture.ransom_quantity
        owned = owner.get(f'/api/v1/worlds/{wid}/commanders/captures').json()
        held = captor.get(f'/api/v1/worlds/{wid}/commanders/captures', params={'direction': 'held'}).json()
        assert owned[0]['commander_id'] == str(commander_id) and held[0]['commander_id'] is None
        paid = command(owner, f'/{wid}/commanders/captures/resolve', {
            'capture_id': str(capture_id), 'action': 'ransom', 'confirm': True})
        assert paid.status_code == 200, paid.text
        with sessions() as db:
            assert db.get(Commander, commander_id).condition == 'ready'
            commander = db.get(Commander, commander_id)
            assert (commander.account_id, commander.base_attributes, commander.equipment) == identity
            assert db.scalar(select(CommanderCapture.ransom_quantity).where(CommanderCapture.id == capture_id)) == price
        complete(wid, mid)
        if losing == 'attacker':
            with sessions() as db:
                target = db.get(Mission, tid)
                assert target.status == 'outbound' and not target.return_plan
            recalled = command(defender, f'/{wid}/missions/{tid}/recall', {})
            assert recalled.status_code == 200, recalled.text
        complete(wid, tid)


def test_real_convoy_loot_returns_physically_and_undelivered_escrow_refunds_exactly_once():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, did, mid, tid, due = battle_setup(operator, attacker, defender, trade=True)
        at(wid, due)
        reports(wid, mid, attacker, defender)
        with sessions() as db:
            receipt, convoy, interceptor = db.get(InterceptionBattle, (wid, mid)), db.get(Mission, tid), db.get(Mission, mid)
            order = db.scalar(select(MarketOrder).where(MarketOrder.mission_id == tid))
            assert receipt.loot == {'steel': 1000} and interceptor.loot == receipt.loot
            assert not convoy.loot and convoy.status == 'completed'
            assert order.phase == 'settled' and order.delivered_milli == 0 and order.seller_credits_milli == 0
            assert order.buyer_refund_milli == order.payment_milli
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'interception_loot')) == 0
            oid, refund = order.id, order.payment_milli
        complete(wid, mid)
        with sessions.begin() as db:
            world = db.get(World, wid)
            buyer, catalog = db.get(City, cid), world_catalog(db, world)
            order = db.get(MarketOrder, oid)
            assert db.get(Mission, mid).delivered['steel'] > 0
            mission = db.get(Mission, mid)
            assert mission.delivered['steel']+stock_state(mission, decode(mission)).abandoned.get('steel', 0) == 1000*Q
            assert claim_payment(db, world, buyer, catalog, order, db.get(Mission, mid).settled_us) == refund
            assert claim_payment(db, world, buyer, catalog, order, db.get(Mission, mid).settled_us) == 0
            assert order.buyer_claimed_milli == refund


def test_rollback_after_actual_casualties_and_reports_then_fresh_worker_retry_records_once():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, _, mid, tid, due = battle_setup(operator, attacker, defender)
        with sessions() as db:
            state = (db.get(Mission, mid).step, dict(db.get(Mission, mid).supplies), db.get(Mission, tid).step)
        with patch('app.commanders.custody.record', side_effect=RuntimeError('after actual field reports')):
            with pytest.raises(RuntimeError, match='after actual field reports'):
                at(wid, due)
        with sessions() as db:
            assert db.get(InterceptionBattle, (wid, mid)) is None
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
            assert (db.get(Mission, mid).step, dict(db.get(Mission, mid).supplies), db.get(Mission, tid).step) == state
        subprocess.run([sys.executable, '-c', 'from uuid import UUID; from app.worker import process_world; '
            f"[process_world(UUID('{wid}')) for _ in range(16)]"], check=True, timeout=60)
        reports(wid, mid, attacker, defender)
        at(wid, due)
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 2
        for mutation in ['UPDATE interception_battles SET loot=\'{}\'::jsonb', 'DELETE FROM interception_battles']:
            with sessions() as db:
                with pytest.raises(DBAPIError):
                    db.execute(text(mutation+' WHERE world_id=:w AND mission_id=:m'), {'w': wid, 'm': mid})
                db.rollback()
        complete(wid, mid)


def test_native_encounter_rejects_a_report_from_another_owned_army_and_rolls_back_actual_effects():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, _, mid, _, due = battle_setup(operator, attacker, defender)
        with sessions() as db:
            other_army = db.scalar(select(Army.id).where(Army.world_id == wid,
                Army.city_id == cid, Army.kind == 'garrison'))
        def wrong_army(*args, **kwargs):
            battle = record_battle(*args, **kwargs)
            if battle.snapshot['source_side'] == 'attacker':
                battle.army_id = other_army
                args[0].flush()
            return battle
        with patch('app.diplomacy.field_encounter.record_battle', side_effect=wrong_army):
            with pytest.raises(DBAPIError, match='matching actual field reports'):
                at(wid, due)
        with sessions() as db:
            assert db.get(InterceptionBattle, (wid, mid)) is None
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
        at(wid, due)
        reports(wid, mid, attacker, defender)
        complete(wid, mid)


def test_return_replan_keeps_original_home_after_a_second_retreat_and_handles_already_home():
    """Real travel/recall plus direct replan boundary; no invented battle."""
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, _, _, body = setup(operator, attacker, defender)
        tid = body.target_mission_id
        with sessions.begin() as db:
            world, trip = db.get(World, wid), db.get(Mission, tid)
            original = decode(trip)
            home = original.points[0]
            # At dispatch the deployed formation is still physically at home.
            zero = turn_home(db, world, world_catalog(db, world), trip, original, trip.settled_us,
                outcome='return_path_fixture')
            assert zero.points == (home,) and zero.durations_us == ()
            trip.status, trip.due_us = 'returning', trip.settled_us
        complete(wid, tid)
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, _, _, body = setup(operator, attacker, defender)
        tid = body.target_mission_id
        for _ in range(3):
            with sessions() as db:
                due = db.get(Mission, tid).due_us
            at(wid, due)
        recalled = command(defender, f'/{wid}/missions/{tid}/recall', {})
        assert recalled.status_code == 200, recalled.text
        for _ in range(2):
            with sessions() as db:
                due = db.get(Mission, tid).due_us
            at(wid, due)
        with sessions.begin() as db:
            world, trip = db.get(World, wid), db.get(Mission, tid)
            plan = decode(trip)
            assert trip.return_plan and trip.step > 0
            home = tuple(trip.plan['points'][0])
            assert plan.points[0] != home
            actual = plan.points[trip.step]
            replanned = turn_home(db, world, world_catalog(db, world), trip, plan, trip.settled_us,
                outcome='return_path_fixture')
            assert replanned.points[0] == actual and replanned.points[-1] == home
            trip.due_us = trip.settled_us+replanned.durations_us[0]
        complete(wid, tid)
