"""Real source supported PvP arrival, not a projected/rolled-back callback.

Initial source/forces/contact/provider spawn/dispatch sight/paused clock are
explicit fixtures. Transport, admission, combat, effects and receipts are real.
"""
import pytest
from uuid import uuid4
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import func, select

from app.combat.models import Battle
from app.combat.service import replay
from app.database import sessions
from app.commanders.custody import record as record_capture
from app.commanders.custody_models import CommanderCapture, CaptureResolution
from app.commanders.models import Commander
from app.commanders import custody
from app.diplomacy.attack_models import CityAttack
from app.diplomacy.coalition_city_models import CoalitionCityBattle, CoalitionCityPair, CoalitionCityParticipant
from app.diplomacy.coalition_city_records import decoded
from app.diplomacy.reinforcement_models import ReinforcementStation
from app.exploration.missions import Mission
from app.military.models import UnitLedger, UnitStack
from app.worlds.models import World
from app.worlds.service import world_catalog
from app.worlds.models import WorldClock
from app.worker import process_world
from app.simulation.models import Outbox
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from tests.test_city import command, player
from tests.test_city_attack_progression import new_worker_at
from tests.test_coalition_city_records import incoming
from tests.test_interception_paid_air import finish
from tests.test_capture_release import resolve, totals


def test_native_capture_failure_rolls_back_whole_city_event_and_concurrent_retry_records_once():
    with player(admin=True) as operator, player() as attacker, player() as host, player() as provider:
        wid, incoming_id, support_id, cut, _ = incoming(operator, attacker, host, provider,
            commanded=True, strong_attacker=True)
        with sessions() as db:
            support = db.get(Mission, support_id)
            commander = db.scalar(select(Commander).where(Commander.world_id == wid, Commander.army_id == support.army_id))
            commander_id = commander.id
            force = db.get(UnitStack, (wid, support.army_id, 'frost_riflemen')).count
        original = custody.record
        def fail_after_actual_receipt(*args, **kwargs):
            receipt = original(*args, **kwargs)
            if receipt is not None:
                raise RuntimeError('Injected after native coalition capture')
            return receipt
        with sessions.begin() as db:
            db.get(WorldClock, wid).game_us = cut
        with patch.object(custody, 'record', side_effect=fail_after_actual_receipt):
            with pytest.raises(RuntimeError, match='Injected after native coalition capture'):
                process_world(wid)
        with sessions() as db:
            assert db.get(CityAttack, (wid, incoming_id)).outcome is None
            assert db.scalar(select(func.count()).select_from(CoalitionCityBattle).where(CoalitionCityBattle.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(CommanderCapture).where(CommanderCapture.world_id == wid)) == 0
            assert db.get(Commander, commander_id).condition == 'ready'
            assert db.get(UnitStack, (wid, support.army_id, 'frost_riflemen')).count == force
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(process_world, [wid, wid]))
        new_worker_at(wid, cut)
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(CoalitionCityBattle).where(CoalitionCityBattle.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 3
            assert db.scalar(select(func.count()).select_from(CommanderCapture).where(CommanderCapture.world_id == wid)) == 1
            assert db.get(Commander, commander_id).condition == 'captured'
        finish(wid, incoming_id)
        finish(wid, support_id)


def test_actual_support_commander_capture_has_native_pair_provenance_and_real_ransom_once():
    with player(admin=True) as operator, player() as attacker, player() as host, player() as provider:
        wid, incoming_id, support_id, cut, _ = incoming(operator, attacker, host, provider,
            commanded=True, strong_attacker=True)
        new_worker_at(wid, cut)
        with sessions() as db:
            order = db.get(CityAttack, (wid, incoming_id))
            assert order.outcome == 'battle'
            capture = db.scalar(select(CommanderCapture).where(CommanderCapture.world_id == wid))
            assert capture is not None
            assert capture.coalition_mission_id == incoming_id
            assert capture.mission_id is None and capture.interception_mission_id is None
            support = db.get(Mission, support_id)
            own = db.get(Battle, capture.losing_battle_id)
            winner = db.get(Battle, capture.winning_battle_id)
            assert own.army_id == support.army_id and own.snapshot['version'] == winner.snapshot['version'] == 2
            assert capture.city_id == support.city_id and capture.captor_city_id == order.city_id
            assert db.get(Commander, capture.commander_id).condition == own.effects['commander']['condition'] == 'captured'
            assert capture.initial_units == 5 and capture.lost_manpower == own.effects['population_lost']
            assert db.get(CoalitionCityPair, (wid, incoming_id, capture.attacker_battle_id, capture.defender_battle_id)) is not None
            assert replay(db, own).matches and replay(db, winner).matches
            world = db.get(World, wid)
            assert record_capture(db, world, world_catalog(db, world), order, own, capture.world_revision) is capture
        listing = provider.get(f'/api/v1/worlds/{wid}/commanders/captures')
        assert listing.status_code == 200 and len(listing.json()) == 1
        held = listing.json()[0]
        assert held['status'] == 'held'
        before = totals(wid, [capture.city_id, capture.captor_city_id])
        assert host.get(f'/api/v1/worlds/{wid}/commanders/captures').json() == []
        assert resolve(host, wid, held).status_code == 404
        key = uuid4()
        paid = resolve(provider, wid, held, key=key)
        assert paid.status_code == 200, paid.text
        after = totals(wid, [capture.city_id, capture.captor_city_id])
        assert before[capture.city_id]-after[capture.city_id] == capture.ransom_quantity*Q
        assert after[capture.captor_city_id]-before[capture.captor_city_id] == capture.ransom_quantity*Q
        repeated = resolve(provider, wid, held, key=key)
        assert repeated.status_code == 200 and repeated.json() == paid.json()
        assert totals(wid, [capture.city_id, capture.captor_city_id]) == after
        with sessions() as db:
            assert db.get(Commander, capture.commander_id).condition == 'ready'
            assert db.scalar(select(func.count()).select_from(CaptureResolution).where(CaptureResolution.world_id == wid)) == 1
        finish(wid, incoming_id)
        finish(wid, support_id)


def test_actual_supported_city_callback_records_all_owners_and_physical_aftermath_once():
    with player(admin=True) as operator, player() as attacker, player() as host, player() as provider:
        wid, incoming_id, support_id, cut, _ = incoming(operator, attacker, host, provider)
        new_worker_at(wid, cut)
        with sessions() as db:
            order = db.get(CityAttack, (wid, incoming_id))
            assert order.outcome == 'battle' and order.settled_us == cut
            attacking = db.get(Battle, order.attacker_battle_id)
            assert attacking.snapshot['version'] == 2
            restored = decoded(db, attacking)
            reports = list(db.scalars(select(Battle).where(Battle.world_id == wid)))
            assert len(reports) == 3 and all(replay(db, b).matches for b in reports)
            assert db.scalar(select(func.count()).select_from(CoalitionCityPair).where(CoalitionCityPair.world_id == wid)) == 2
            assert db.scalar(select(func.count()).select_from(CoalitionCityBattle).where(CoalitionCityBattle.world_id == wid)) == 1
            support = db.get(Mission, support_id)
            own = next(b for b in reports if b.army_id == support.army_id)
            outcome = next(f for f in restored.result.defenders if f.initial.army_id == support.army_id)
            for stack in outcome.survivors:
                row = db.get(UnitStack, (wid, support.army_id, stack.unit))
                assert (row.count, row.wound_milli) == (stack.count, stack.wound_milli)
            station = db.get(ReinforcementStation, (wid, support_id))
            if not any(s.count for s in outcome.survivors):
                assert support.status == 'completed' and station.outcome == 'lost'
            elif outcome.withdrawn:
                assert support.status == 'returning' and station.outcome == 'retreated'
            else:
                assert support.status == 'outbound' and station.closed_us is None
            assert own.effects.get('resources_lost_milli', {}) == {}
            assert db.scalar(select(func.count()).select_from(Outbox).where(Outbox.world_id == wid,
                Outbox.account_id == own.account_id, Outbox.kind == 'battle_completed')) == 1
            hashes = {b.id:b.result_hash for b in reports}
            ledger_count = db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == wid, UnitLedger.reason == 'battle_casualties'))
        new_worker_at(wid, cut)
        with sessions() as db:
            assert {b.id:b.result_hash for b in db.scalars(select(Battle).where(Battle.world_id == wid))} == hashes
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == wid, UnitLedger.reason == 'battle_casualties')) == ledger_count
        assert attacker.get(f'/api/v1/worlds/{wid}/reports/{attacking.id}').status_code == 200
        assert provider.get(f'/api/v1/worlds/{wid}/reports/{own.id}').status_code == 200
        assert host.get(f'/api/v1/worlds/{wid}/reports/{own.id}').status_code == 404
        with sessions() as db:
            held = db.get(Mission, support_id).status == 'outbound'
        if held:
            assert command(provider, f'/{wid}/missions/{support_id}/recall', {}).status_code == 200
        finish(wid, incoming_id)
        finish(wid, support_id)
        with sessions() as db:
            assert db.get(Mission, incoming_id).status == db.get(Mission, support_id).status == 'completed'
            assert all(replay(db, b).matches for b in db.scalars(select(Battle).where(Battle.world_id == wid)))


@pytest.mark.parametrize('denial', ['protected', 'non_aggression', 'allied'])
def test_ineligible_support_stands_down_physically_without_shielding_host_or_violating_pair(denial):
    with player(admin=True) as operator, player() as attacker, player() as host, player() as provider:
        wid, incoming_id, support_id, cut, _ = incoming(operator, attacker, host, provider,
            provider_protected=denial == 'protected', provider_treaty=None if denial == 'protected' else denial)
        with sessions() as db:
            army_id = db.get(Mission, support_id).army_id
            before = db.get(UnitStack, (wid, army_id, 'frost_riflemen')).count
        new_worker_at(wid, cut)
        with sessions() as db:
            order = db.get(CityAttack, (wid, incoming_id))
            assert order.outcome == 'battle'
            # With no legal foreign defender left, retain the two-party engine.
            assert db.get(Battle, order.attacker_battle_id).snapshot['version'] == 1
            mission = db.get(Mission, support_id)
            station = db.get(ReinforcementStation, (wid, support_id))
            assert mission.status == 'returning' and mission.recall_requested_us is None
            assert mission.due_us > cut and station.closed_us == cut and station.outcome == 'blocked'
            assert db.get(UnitStack, (wid, army_id, 'frost_riflemen')).count == before
            assert db.scalar(select(func.count()).select_from(CoalitionCityParticipant).where(
                CoalitionCityParticipant.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid,
                Battle.army_id == army_id)) == 0
        finish(wid, incoming_id)
        finish(wid, support_id)
