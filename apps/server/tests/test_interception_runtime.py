"""Real source-gated patrol/recall/return; explicit force/geometry boundaries."""
import subprocess
import sys
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.cities.models import City
from app.database import sessions
from app.diplomacy.interception_dispatch import dispatch
from app.diplomacy.interception_battles import FieldEncounter, FieldPair, InterceptionBattle
from app.combat.models import Battle
from app.diplomacy.patrol_models import InterceptionPatrol
from app.exploration.mission_queue import decode
from app.exploration.mission_service import mission_view
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.geography import region
from app.exploration.travel import consume, initial_supplies
from app.military.models import Army, UnitStack
from app.logistics.supply_service import recipient
from app.worlds.models import World, WorldClock
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_dispatch import setup
from tests.test_city_attack_progression import owned_army
from tests.test_relations_api import act


def launched(operator, attacker, defender, *, seconds=600, single=False):
    wid, cid, _, actor, body = setup(operator, attacker, defender)
    if single:
        aid = UUID(owned_army(attacker, wid, body.army_id, 1, 'One actual patrol soldier'))
        body = body.model_copy(update={'army_id': aid})
    with sessions.begin() as db:
        target = db.get(Mission, body.target_mission_id)
        route = decode(target).points
        home = db.get(CityPosition, (wid, cid))
        # Choose a nearby empty ambush tile. Only this test fixture consults the
        # route to ensure a deterministic miss; dispatch receives no itinerary.
        chosen = next((x, y) for x in range(home.x-1, home.x+2) for y in range(home.y-1, home.y+2)
            if 0 <= x < 256 and 0 <= y < 256 and (x, y) != (home.x, home.y) and (x, y) not in route)
        result = dispatch(db, db.get(World, wid), actor, uuid4(), body.model_copy(update={
            'x': chosen[0], 'y': chosen[1], 'patrol_seconds': seconds}))
        mid = UUID(result.result['mission_id'])
        plan = decode(db.get(Mission, mid))
    return wid, cid, mid, plan


def complete(wid, mid):
    for _ in range(32):
        with sessions() as db:
            mission = db.get(Mission, mid)
            if mission.status == 'completed':
                return
            due = mission.due_us
        at(wid, due)
    pytest.fail('Physical patrol return failed to complete within its real route')


@pytest.mark.parametrize('seconds', [0, 600])
def test_actual_patrol_waits_at_ambush_until_exclusive_expiry_and_physically_returns_once(seconds):
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, mid, original = launched(operator, attacker, defender, seconds=seconds)
        arrival = sum(original.durations_us[:original.turn_index])
        at(wid, arrival-1)
        with sessions() as db:
            assert db.get(InterceptionPatrol, (wid, mid)).arrived_us is None
        at(wid, arrival)
        with sessions() as db:
            mission, patrol = db.get(Mission, mid), db.get(InterceptionPatrol, (wid, mid))
            assert patrol.arrived_us == arrival and patrol.expires_us == arrival+seconds*1000000
            if seconds:
                assert mission.step == original.turn_index and mission.status == 'outbound'
                assert mission.due_us == patrol.expires_us and patrol.closed_us is None
                assert decode(mission).points[mission.step] == original.points[original.turn_index]
                assert mission_view(mission, db.get(Army, mission.army_id), arrival).return_us is None
                assert recipient(db, db.get(World, wid), db.get(City, cid), mid).id == mid
            else:
                assert patrol.outcome == 'missed' and mission.status == 'returning'
                assert mission.due_us > arrival and decode(mission).points[0] == original.points[original.turn_index]
        if seconds:
            expiry = arrival+seconds*1000000
            at(wid, expiry-1)
            with sessions() as db:
                assert db.get(InterceptionPatrol, (wid, mid)).closed_us is None
                assert db.get(Mission, mid).step == original.turn_index
            with sessions.begin() as db:
                db.get(WorldClock, wid).game_us = expiry
            subprocess.run([sys.executable, '-c', 'from uuid import UUID; from app.worker import process_world; '
                f"[process_world(UUID('{wid}')) for _ in range(16)]"], check=True, timeout=60)
            with sessions() as db:
                mission, patrol = db.get(Mission, mid), db.get(InterceptionPatrol, (wid, mid))
                assert patrol.closed_us == expiry and patrol.outcome == 'missed'
                assert mission.step == 0 and mission.status == 'returning' and mission.due_us > expiry
                assert mission.supplies == consume(original, initial_supplies(original), expiry)
                assert mission.outcome == 'interception_missed'
                assert recipient(db, db.get(World, wid), db.get(City, cid), mid).id == mid
            assert command(attacker, f'/{wid}/missions/{mid}/recall', {}).status_code == 409
        complete(wid, mid)
        with sessions() as db:
            mission = db.get(Mission, mid)
            plan = decode(mission)
            assert mission.status == 'completed' and db.get(Army, mission.army_id).status == 'stationed'
            assert plan.points[mission.step] == original.points[0]
            expected = consume(original, initial_supplies(original), mission.settled_us)
            abandoned = stock_state(mission, plan).abandoned
            assert {r: mission.returned[r]+abandoned.get(r, 0) for r in expected} == expected
            assert mission.supplies == {'food': 0, 'fuel': 0}
            final = (mission.settled_us, dict(mission.returned), db.get(WorldClock, wid).revision)
        at(wid, final[0])
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert (mission.settled_us, dict(mission.returned), db.get(WorldClock, wid).revision) == final


def test_owner_recall_during_real_hold_consumes_only_elapsed_wait_then_returns_from_actual_tile():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, mid, original = launched(operator, attacker, defender)
        arrival = sum(original.durations_us[:original.turn_index])
        at(wid, arrival+1000000)
        requested = command(attacker, f'/{wid}/missions/{mid}/recall', {})
        assert requested.status_code == 200, requested.text
        with sessions() as db:
            mission, patrol = db.get(Mission, mid), db.get(InterceptionPatrol, (wid, mid))
            assert patrol.closed_us == arrival+1000000 and patrol.outcome == 'recalled'
            assert mission.status == 'returning' and mission.recall_requested_us == patrol.closed_us
            assert mission.recalled_us == patrol.closed_us and mission.due_us > patrol.closed_us
            assert decode(mission).points[0] == original.points[original.turn_index]
            assert mission.supplies == consume(original, initial_supplies(original), patrol.closed_us)
        complete(wid, mid)
        denied = command(attacker, f'/{wid}/missions/{mid}/recall', {})
        assert denied.status_code == 409


def test_actual_hour_without_carried_food_destroys_single_unit_patrol_without_teleport_or_refund():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, mid, original = launched(operator, attacker, defender, seconds=3600, single=True)
        arrival = sum(original.durations_us[:original.turn_index])
        at(wid, arrival)
        with sessions.begin() as db:
            mission = db.get(Mission, mid)
            # Explicit shortage boundary, not a mocked casualty/result.
            mission.supplies = {'food': 0, 'fuel': 0}
            population = db.get(City, cid).population
        at(wid, arrival+3600000000)
        with sessions() as db:
            mission, patrol = db.get(Mission, mid), db.get(InterceptionPatrol, (wid, mid))
            assert mission.status == 'completed' and mission.outcome == 'destroyed'
            assert patrol.outcome == 'lost' and patrol.closed_us == arrival+3600000000
            assert mission.returned == {} and mission.return_plan == {}
            assert db.get(Army, mission.army_id).status == 'stationed'
            assert db.get(UnitStack, (wid, mission.army_id, 'frost_riflemen')).count == 0
            assert db.get(City, cid).population < population


def test_approach_recall_turns_only_at_real_tile_boundary_without_starting_patrol():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, mid, original = launched(operator, attacker, defender)
        requested = command(attacker, f'/{wid}/missions/{mid}/recall', {})
        assert requested.status_code == 200, requested.text
        with sessions() as db:
            mission = db.get(Mission, mid)
            due = mission.due_us
            assert mission.status == 'outbound' and mission.step == 0
            assert mission.recalled_us is None and mission.recall_requested_us == 0
        at(wid, due)
        with sessions() as db:
            mission, patrol = db.get(Mission, mid), db.get(InterceptionPatrol, (wid, mid))
            assert patrol.arrived_us is None and patrol.expires_us is None
            assert patrol.outcome == 'recalled' and patrol.closed_us == due
            assert mission.recalled_us == due and mission.status == 'returning'
            assert decode(mission).points[0] == original.points[1]
        complete(wid, mid)


def test_native_patrol_rejects_forged_arrival_extensions_partial_nulls_and_historical_edits():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, mid, original = launched(operator, attacker, defender)
        with sessions() as db:
            with pytest.raises(DBAPIError):
                db.execute(text('UPDATE interception_patrols SET arrived_us=0,expires_us=600000000 '
                    'WHERE world_id=:w AND mission_id=:m'), {'w': wid, 'm': mid})
            db.rollback()
        arrival = sum(original.durations_us[:original.turn_index])
        at(wid, arrival)
        for mutation in ['expires_us=expires_us+1', 'arrived_us=NULL', 'closed_us=0,outcome=\'missed\'',
                         'closed_us=arrived_us,outcome=NULL', 'closed_us=arrived_us,outcome=\'missed\'']:
            with sessions() as db:
                with pytest.raises(DBAPIError):
                    db.execute(text('UPDATE interception_patrols SET '+mutation+
                        ' WHERE world_id=:w AND mission_id=:m'), {'w': wid, 'm': mid})
                db.rollback()
        complete(wid, mid)
        for statement in ['UPDATE interception_patrols SET outcome=\'blocked\'', 'DELETE FROM interception_patrols']:
            with sessions() as db:
                with pytest.raises(DBAPIError):
                    db.execute(text(statement+' WHERE world_id=:w AND mission_id=:m'), {'w': wid, 'm': mid})
                db.rollback()


@pytest.mark.parametrize('blocked', [False, True])
def test_actual_target_movement_into_waiting_patrol_checks_fresh_legality_and_resolves_real_combat(blocked):
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, did, actor, body = setup(operator, attacker, defender)
        with sessions.begin() as db:
            target = db.get(Mission, body.target_mission_id)
            target_plan = decode(target)
            chosen = target_plan.points[2]
            pos = db.get(CityPosition, (wid, cid))
            # One physical interceptor leg versus two actual target legs.
            home = (chosen[0], chosen[1]+1)
            assert home not in target_plan.points[:3]
            pos.x, pos.y = home
            db.get(City, cid).region = region(home)
            sent = dispatch(db, db.get(World, wid), actor, uuid4(), body.model_copy(update={
                'x': chosen[0], 'y': chosen[1], 'patrol_seconds': 3600}))
            mid = UUID(sent.result['mission_id'])
            arrival = db.get(Mission, mid).due_us
            target_arrival = sum(target_plan.durations_us[:2])
            assert arrival < target_arrival < arrival+3600000000
        if blocked:
            proposal = act(attacker, wid, did, 'propose', 4, relation='non_aggression')
            assert proposal.status_code == 200, proposal.text
            accepted = act(defender, wid, cid, 'accept', 5,
                proposal_id=proposal.json()['result']['relation']['proposal']['id'])
            assert accepted.status_code == 200, accepted.text
        at(wid, arrival)
        with sessions() as db:
            assert db.get(InterceptionPatrol, (wid, mid)).closed_us is None
            assert db.get(Mission, mid).step == 1
        # A legal real collision resolves before the moving target continues.
        if blocked:
            at(wid, target_arrival)
            with sessions() as db:
                patrol, mission = db.get(InterceptionPatrol, (wid, mid)), db.get(Mission, mid)
                assert patrol.outcome == 'blocked' and patrol.closed_us == target_arrival
                assert mission.status == 'returning' and mission.due_us > target_arrival
                assert mission.outcome == 'interception_blocked'
            complete(wid, mid)
            return
        at(wid, target_arrival)
        with sessions() as db:
            patrol = db.get(InterceptionPatrol, (wid, mid))
            receipt = db.get(InterceptionBattle, (wid, mid))
            assert patrol.closed_us == target_arrival and patrol.outcome == 'battle'
            assert receipt is not None and receipt.settled_us == target_arrival
            with pytest.raises(DBAPIError, match='Missing opposing field reports'), db.begin_nested():
                db.add(FieldPair(world_id=wid, mission_id=mid, attacker_battle_id=receipt.attacker_battle_id,
                                 defender_battle_id=receipt.defender_battle_id))
                db.flush()
            with pytest.raises(DBAPIError, match='Invalid field encounter'), db.begin_nested():
                db.add(FieldEncounter(world_id=wid, mission_id=mid, snapshot={}, snapshot_hash='0'*64,
                                      result={}, result_hash='0'*64))
                db.flush()
            assert db.get(Battle, receipt.attacker_battle_id).result['winner'] == 'attacker'
            assert db.get(Mission, body.target_mission_id).status == 'completed'
        complete(wid, mid)
