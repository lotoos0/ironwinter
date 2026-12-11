"""Real native NPC callbacks, reports/recovery and physical support aftermath.

Source, force/contact, camp warning and monotonic paused clock are explicit
fixtures. No encounter admission, calculated result, effects or return is mocked.
"""
from uuid import uuid4
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from app.cities.models import City
from app.combat.models import Battle
from app.combat.service import replay
from app.database import sessions
from app.diplomacy.protection_models import BattleRecovery
from app.diplomacy.reinforcement_models import ReinforcementStation
from app.diplomacy.reinforcement_raid_models import ReinforcementRaidBattle, ReinforcementRaidParticipant
from app.diplomacy.reinforcement_raid_records import decoded
from app.economy.engine import Trace
from app.economy.kernel import replan_city, settle_economy_timeline
from app.economy.persistence import load_state, save_state
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.military.models import Army, UnitLedger, UnitStack
from app.military.persistence import garrison
from app.npc.raids import Raid
from app.simulation.models import Outbox
from app.worlds.models import World
from app.worlds.service import world_catalog
from app.worker import process_world
from tests.test_city import player
from tests.test_city_attack_progression import new_worker_at
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_raid_records import cleanup, departed


def test_native_event_failure_after_real_recording_rolls_back_and_concurrent_retry_is_once_only():
    from app.diplomacy import reinforcement_raid_combat
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, body, mid, rid, boundary = departed(operator, host, provider,
            camp_count=400, camp_unit='heavy_gunners')
        with sessions() as db:
            mission = db.get(Mission, mid)
            before = (mission.settled_us, dict(mission.supplies), dict(mission.provisions))
            population = db.get(City, mission.city_id).population
            units = [(s.unit, s.count, s.wound_milli) for s in db.scalars(select(UnitStack).where(
                UnitStack.world_id == wid, UnitStack.army_id == body.army_id))]
        original = reinforcement_raid_combat.record
        def fail_after_actual_record(*args, **kwargs):
            reports = original(*args, **kwargs)
            assert len(reports) == 2
            assert sum(r.effects['population_lost'] for r in reports) > 0
            raise RuntimeError('Injected after actual native record')
        with patch.object(reinforcement_raid_combat, 'record', side_effect=fail_after_actual_record):
            with pytest.raises(RuntimeError, match='Injected after actual native record'):
                at(wid, boundary)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert (mission.settled_us, mission.supplies, mission.provisions) == before
            assert db.get(City, mission.city_id).population == population
            assert [(s.unit, s.count, s.wound_milli) for s in db.scalars(select(UnitStack).where(
                UnitStack.world_id == wid, UnitStack.army_id == body.army_id))] == units
            assert db.get(Raid, rid).phase == 'outbound' and db.get(Raid, rid).battle_id is None
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(ReinforcementRaidBattle).where(
                ReinforcementRaidBattle.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == wid, UnitLedger.reason == 'battle_casualties')) == 0
        # Two real sessions contend for the same world event; no result is patched.
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(process_world, [wid, wid]))
        new_worker_at(wid, boundary)
        with sessions() as db:
            reports = list(db.scalars(select(Battle).where(Battle.world_id == wid)))
            assert len(reports) == 2 and all(replay(db, report).matches for report in reports)
            assert db.scalar(select(func.count()).select_from(ReinforcementRaidBattle).where(
                ReinforcementRaidBattle.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(Outbox).where(Outbox.world_id == wid,
                Outbox.kind == 'battle_completed')) == 1
            raid = db.get(Raid, rid)
            returning_due = raid.due_us
            assert db.get(Mission, mid).status == 'completed'
        at(wid, returning_due)
        with sessions() as db:
            assert db.get(Raid, rid).phase == 'completed'


@pytest.mark.parametrize('case', ['held', 'defeated', 'withdrawn', 'commanded'])
def test_real_raid_arrival_owns_losses_report_recovery_and_physical_aftermath(case):
    with player(admin=True) as operator, player() as host, player() as provider:
        heavy = case == 'defeated'
        wid, _, body, mid, rid, boundary = departed(operator, host, provider,
            commanded=case == 'commanded', camp_count=400 if heavy else 2,
            camp_unit='heavy_gunners' if heavy else 'frost_riflemen')
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            catalog = world_catalog(db, world)
            recipient = db.get(City, body.recipient_city_id)
            host_army = garrison(db, recipient)
            host_id = host_army.id
            m = db.get(Mission, mid)
            original_due, original_expiry = m.due_us, db.get(ReinforcementStation, (wid, mid)).expires_us
            original_plan = m.plan_hash
            if heavy:
                # Explicit actual garrison starting force, not forged losses.
                db.add(UnitStack(world_id=wid, army_id=host_id, unit='frost_riflemen', count=20, wound_milli=0))
                db.flush()
                db.add(UnitLedger(world_id=wid, army_id=host_id, unit='frost_riflemen', delta=20,
                    reason='reinforcement_host_fixture', correlation_id=uuid4(), game_us=m.settled_us))
                replan_city(db, world, recipient, catalog)
            if case == 'withdrawn':
                own = db.get(City, m.city_id)
                departure = db.get(Raid, rid).changed_us
                state, _ = settle_economy_timeline(db, world, own, catalog, departure)
                assert state.time_us == departure
                state.morale = 0
                save_state(db, world, own, catalog, state, Trace(), uuid4())
                replan_city(db, world, own, catalog)
        # A fresh worker, not a direct replacement handler, owns the callback.
        new_worker_at(wid, boundary)
        with sessions() as db:
            raid = db.get(Raid, rid)
            assert raid.battle_id is not None and raid.phase in {'returning', 'completed'}
            host_report = db.get(Battle, raid.battle_id)
            assert host_report.snapshot['version'] == 2 and host_report.army_id == host_id
            owned = decoded(db, host_report)
            reports = list(db.scalars(select(Battle).where(Battle.world_id == wid)))
            assert len(reports) == 2 and {r.army_id for r in reports} == {host_id, body.army_id}
            assert db.scalar(select(func.count()).select_from(ReinforcementRaidBattle).where(
                ReinforcementRaidBattle.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(ReinforcementRaidParticipant).where(
                ReinforcementRaidParticipant.world_id == wid)) == 2
            for report in reports:
                assert replay(db, report).matches
            support_report = next(r for r in reports if r.army_id == body.army_id)
            own_outcome = next(f for f in owned.result.defenders if f.initial.army_id == body.army_id)
            assert support_report.effects['resources_lost_milli'] == {}
            notices = list(db.scalars(select(Outbox).where(Outbox.world_id == wid,
                Outbox.account_id == support_report.account_id, Outbox.kind == 'battle_completed')))
            assert len(notices) == 1
            assert notices[0].revision == owned.encounter.world_revision
            mission, station = db.get(Mission, mid), db.get(ReinforcementStation, (wid, mid))
            assert mission.plan_hash == original_plan and station.expires_us == original_expiry
            assert mission.recall_requested_us is None
            receipt = db.get(BattleRecovery, (wid, host_report.id))
            assert db.get(BattleRecovery, (wid, support_report.id)) is None
            if heavy:
                assert owned.result.winner == 'attacker' and receipt is not None
                assert receipt.initial_hp_milli == 20*100*1000
                assert receipt.lost_manpower == host_report.effects['population_lost']
                assert receipt.lost_manpower < sum(r.effects['population_lost'] for r in reports)
                assert mission.status == 'completed' and station.outcome == 'lost'
                assert db.get(Army, body.army_id).status == 'stationed'
                assert load_state(db, db.get(World, wid), db.get(City, support_report.city_id),
                    world_catalog(db, db.get(World, wid))).population >= 0
            elif case == 'withdrawn':
                assert own_outcome.withdrawn and any(s.count for s in own_outcome.survivors)
                assert mission.status == 'returning' and station.outcome == 'retreated'
                assert mission.due_us > boundary and decode(mission).points[-1] == tuple(mission.plan['points'][0])
                assert receipt is None
            else:
                assert owned.result.winner == 'defender' and receipt is None
                assert mission.status == 'outbound' and station.closed_us is None
                assert mission.due_us == original_due and not mission.return_plan
            if case == 'commanded':
                assert support_report.effects['commander']['experience_gained'] >= 0
            hashes = {r.id: r.result_hash for r in reports}
            losses = db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == wid, UnitLedger.reason == 'battle_casualties'))
        # Identical physical boundary after process restart cannot duplicate FX.
        new_worker_at(wid, boundary)
        with sessions() as db:
            assert {r.id: r.result_hash for r in db.scalars(select(Battle).where(Battle.world_id == wid))} == hashes
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == wid, UnitLedger.reason == 'battle_casualties')) == losses
        for client, report in [(host, host_report), (provider, support_report)]:
            path = f'/api/v1/worlds/{wid}/reports/{report.id}'
            assert client.get(path).status_code == 200
            assert client.get(path+'/replay').json()['matches']
        if case in {'held', 'commanded'}:
            cleanup(provider, wid, mid)
        elif case == 'withdrawn':
            finish(wid, mid)
        with sessions() as db:
            raid = db.get(Raid, rid)
            due = raid.due_us if raid.phase == 'returning' else None
        if due is not None:
            at(wid, due)
        with sessions() as db:
            assert db.get(Raid, rid).phase == 'completed'
            assert db.get(Mission, mid).status == 'completed'
