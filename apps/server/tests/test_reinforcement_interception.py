"""Actual direct interception of an owned reinforcement on its physical route.

Source, initial forces, contact, city geometry and clock are explicit fixtures;
no fabricated encounter, casualties, reports, custody or movement outcomes.
"""
from uuid import UUID, uuid4
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.cities.models import City
from app.database import sessions
from app.commanders.custody_models import CommanderCapture
from app.commanders.models import Commander
from app.diplomacy.interception_dispatch import InterceptionCommand, dispatch
from app.diplomacy.interception_battles import InterceptionBattle
from app.diplomacy.reinforcement_models import ReinforcementStation
from app.exploration.geography import region
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army, UnitLedger, UnitStack
from app.worlds.models import World
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_city_attack_progression import new_worker_at
from tests.test_interception_combat import reports
from tests.test_interception_dispatch import acquire_equipped
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_dispatch import scenario
from tests.test_reinforcement_runtime import send
from tests.test_relations_api import act, discover


@pytest.mark.parametrize(('losing', 'commanded', 'stationary'), [
    ('defender', False, False), ('attacker', False, False), ('defender', True, False),
    ('defender', False, True), ('attacker', False, True)])
def test_actual_reinforcement_fights_owned_interceptor_with_physical_aftermath(losing, commanded, stationary):
    with player(admin=True) as operator, player() as host, player() as provider, player() as attacker:
        wid, cid, actor, body = scenario(operator, host, provider,
            force=20 if losing == 'attacker' else 1, interception=True)
        commander_id = None
        if commanded:
            commander_id = UUID(acquire_equipped(provider, wid, cid))
            assigned = command(provider, f'/{wid}/commanders/change', {'commander_id': str(commander_id),
                'action': 'assign', 'role': 'army', 'target_id': str(body.army_id)})
            assert assigned.status_code == 200, assigned.text
        joined = command(attacker, f'/{wid}/join', {'city_name': 'Field interceptor', 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
        aid = UUID(joined.json()['result']['city_id'])
        troops = command(attacker, f'/{wid}/armies', {'name': 'Actual field interceptor'})
        assert troops.status_code == 200, troops.text
        army = UUID(troops.json()['result']['army_id'])
        with sessions.begin() as db:
            count = 1 if losing == 'attacker' else 100
            db.add(UnitStack(world_id=wid, army_id=army, unit='frost_riflemen', count=count, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=army, unit='frost_riflemen', delta=count,
                reason='field_interceptor_fixture', correlation_id=uuid4(), game_us=0))
        discover(wid, attacker, cid)
        discover(wid, provider, aid)
        # A friendly grant does not waive beginner protection. Actual hostile
        # initiation by the provider forfeits its own protection first.
        assert act(provider, wid, aid, 'declare_war', 0).status_code == 200
        target_id = UUID(send(wid, actor, body, uuid4()).result['mission_id'])
        if stationary:
            with sessions() as db:
                target = db.get(Mission, target_id)
                plan = decode(target)
                stationed_at = target.started_us+sum(plan.durations_us[:plan.turn_index])
            at(wid, stationed_at)
        with sessions.begin() as db:
            target = db.get(Mission, target_id)
            plan = decode(target)
            point = plan.points[target.step] if stationary else plan.points[2]
            home = db.get(CityPosition, (wid, aid))
            home.x, home.y = point[0], point[1]+1
            owner = db.get(City, aid)
            owner.region = region((home.x, home.y))
            result = dispatch(db, db.get(World, wid), owner.account_id, uuid4(), InterceptionCommand(
                army_id=army, target_mission_id=target_id, x=point[0], y=point[1],
                patrol_seconds=3600, expected_pair_revision=1, confirm_losses=True))
            mid = UUID(result.result['mission_id'])
            arrival = db.get(Mission, mid).due_us
            due = arrival if stationary else target.started_us+sum(plan.durations_us[:2])
            if stationary:
                assert target.settled_us < arrival < target.due_us
            else:
                assert arrival < due < arrival+3600_000_000
        at(wid, arrival)
        if commanded:
            with sessions() as db:
                target = db.get(Mission, target_id)
                before = (target.step, dict(target.supplies), target.status)
            with patch('app.diplomacy.field_encounter.notify', side_effect=RuntimeError('after-support-aftermath')):
                with pytest.raises(RuntimeError, match='after-support-aftermath'):
                    at(wid, due)
            with sessions() as db:
                target = db.get(Mission, target_id)
                assert (target.step, dict(target.supplies), target.status) == before
                assert db.get(ReinforcementStation, (wid, target_id)).closed_us is None
                assert db.get(InterceptionBattle, (wid, mid)) is None
                assert db.scalar(select(CommanderCapture).where(CommanderCapture.world_id == wid)) is None
            new_worker_at(wid, due)
        else:
            at(wid, due)
        reports(wid, mid, attacker, provider)
        with sessions() as db:
            receipt = db.get(InterceptionBattle, (wid, mid))
            assert receipt.target_city_id == cid
            target = db.get(Mission, target_id)
            station = db.get(ReinforcementStation, (wid, target_id))
            assert (station.arrived_us is not None) == stationary
            if losing == 'defender':
                assert target.status == 'completed' and station.outcome == 'lost' and station.closed_us == due
            else:
                assert target.status == 'outbound' and not target.return_plan
                assert station.closed_us is None and station.outcome is None
            assert target.recall_requested_us is None
            assert db.get(Army, target.army_id).account_id == actor
            assert host.get(f'/api/v1/worlds/{wid}/reports/{receipt.defender_battle_id}').status_code == 404
            if commanded:
                capture = db.scalar(select(CommanderCapture).where(CommanderCapture.world_id == wid))
                assert capture.commander_id == commander_id and capture.interception_mission_id == mid
                assert capture.mission_id is None and capture.coalition_mission_id is None
                assert capture.account_id == actor
                capture_id = capture.id
        if commanded:
            paid = command(provider, f'/{wid}/commanders/captures/resolve', {
                'capture_id': str(capture_id), 'action': 'ransom', 'confirm': True})
            assert paid.status_code == 200, paid.text
            with sessions() as db:
                assert db.get(Commander, commander_id).condition == 'ready'
        finish(wid, mid)
        finish(wid, target_id)
