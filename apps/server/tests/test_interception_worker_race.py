"""Independent worker processes contend for one actual due field encounter.

Initial source/forces/geometry/clock and gear are explicit boundary fixtures;
actual battle, cargo, custody, reports, economy and native transactions are real.
"""
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
from threading import Barrier

import pytest
from sqlalchemy import func, select

from app.cities.models import Ledger
from app.commanders.custody_models import CommanderCapture
from app.commanders.models import CommanderReward
from app.combat.models import Battle
from app.database import sessions
from app.diplomacy.interception_battles import InterceptionBattle
from app.exploration.missions import Mission
from app.market.models import MarketOrder
from app.military.models import UnitLedger, UnitStack
from app.worlds.models import World, WorldClock
from tests.test_city import command, player
from tests.test_interception_combat import battle_setup, reports
from tests.test_interception_runtime import complete


def persisted(wid, mid, tid):
    with sessions() as db:
        trips = [db.get(Mission, identifier) for identifier in (mid, tid)]
        return (tuple(db.scalar(select(func.count()).select_from(model).where(model.world_id == wid))
            for model in (Battle, InterceptionBattle, CommanderCapture, CommanderReward, UnitLedger, Ledger)),
            tuple((trip.status, trip.step, trip.settled_us, trip.due_us, dict(trip.supplies), dict(trip.loot))
                for trip in trips),
            tuple(db.execute(select(UnitStack.army_id, UnitStack.unit, UnitStack.count, UnitStack.wound_milli).where(
                UnitStack.world_id == wid).order_by(UnitStack.army_id, UnitStack.unit)).all()))


@pytest.mark.parametrize('losing', ['attacker', 'defender'])
def test_two_fresh_worker_processes_apply_one_battle_custody_and_cargo_then_restart_is_read_only(losing):
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, _, mid, tid, due = battle_setup(operator, attacker, defender,
            losing=losing, commander=True, trade=losing == 'defender')
        with sessions.begin() as db:
            db.scalar(select(World).where(World.id == wid).with_for_update())
            db.get(WorldClock, wid).game_us = due
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
        ready = Barrier(2)
        code = ('from uuid import UUID; from app.worker import process_world; '
            f"process_world(UUID('{wid}')); print('WORLD_PASS_OK')")

        def run():
            ready.wait(timeout=10)
            result = subprocess.run([sys.executable, '-c', code], check=True,
                capture_output=True, text=True, timeout=30)
            assert result.stdout.strip() == 'WORLD_PASS_OK'

        with ThreadPoolExecutor(max_workers=2) as workers:
            pending = [workers.submit(run) for _ in range(2)]
            for future in pending:
                future.result(timeout=40)
        reports(wid, mid, attacker, defender)
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 2
            assert db.scalar(select(func.count()).select_from(InterceptionBattle).where(InterceptionBattle.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(CommanderCapture).where(CommanderCapture.world_id == wid)) == 1
            capture = db.scalar(select(CommanderCapture).where(CommanderCapture.world_id == wid))
            assert capture.interception_mission_id == mid
            receipt = db.get(InterceptionBattle, (wid, mid))
            if losing == 'defender':
                assert receipt.loot == {'steel': 1000}
                order = db.scalar(select(MarketOrder).where(MarketOrder.mission_id == tid))
                assert order.phase == 'settled' and order.buyer_refund_milli == order.payment_milli
                assert order.seller_credits_milli == 0
            else:
                assert not receipt.loot and db.get(Mission, tid).status == 'outbound'
        before = persisted(wid, mid, tid)
        subprocess.run([sys.executable, '-c', code], check=True, capture_output=True, text=True, timeout=30)
        assert persisted(wid, mid, tid) == before
        if losing == 'attacker':
            response = command(defender, f'/{wid}/missions/{tid}/recall', {})
            assert response.status_code == 200, response.text
        complete(wid, mid)
        complete(wid, tid)
