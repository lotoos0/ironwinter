"""Actual economy catch-up before collision; delayed-frame boundary fixtures.

These tests deliberately extend a pending leg's due timestamps to exercise
multi-hour bounded settlement. They do not claim a normal physical journey or
battle. No economy result, ledger, checkpoint or SQL query is mocked.
"""
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import City, Ledger
from app.database import sessions
from app.diplomacy.interception_dispatch import dispatch
from app.diplomacy.interception_economy import settle_counterparts
from app.diplomacy.patrol_models import InterceptionPatrol
from app.economy.kernel import replan_city, settle_economy_timeline
from app.economy.models import EconomyCheckpoint
from app.exploration.missions import Mission
from app.exploration.mission_queue import decode
from app.exploration.models import CityPosition
from app.exploration.geography import region
from app.military.models import Army, UnitLedger, UnitStack
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_dispatch import setup

HOUR = 3600000000


def boundary(operator, attacker, defender, *, meeting=True, seconds=600):
    wid, cid, did, actor, body = setup(operator, attacker, defender)
    if not meeting:
        body = body.model_copy(update={'y': body.y+1})
    with sessions.begin() as db:
        sent = dispatch(db, db.get(World, wid), actor, uuid4(), body.model_copy(update={'patrol_seconds': seconds}))
        mid = UUID(sent.result['mission_id'])
        # Explicit delayed physical-frame inputs; original paid plan/hash and
        # immutable ownership are untouched. No step/arrival/result is forged.
        db.get(Mission, mid).due_us = 12*HOUR
        db.get(Mission, body.target_mission_id).due_us = 13*HOUR
        db.get(WorldClock, wid).game_us = 12*HOUR
    return wid, cid, did, mid


def physical(db, wid, mid):
    mission, patrol = db.get(Mission, mid), db.get(InterceptionPatrol, (wid, mid))
    return (mission.step, mission.due_us, mission.settled_us, dict(mission.supplies), mission.status,
        mission.plan_hash, patrol.arrived_us, patrol.closed_us)


def retire(db, wid, mid):
    # Cleanup of delayed-frame fixtures only; not a claimed physical return.
    mission = db.get(Mission, mid)
    mission.status, mission.outcome = 'completed', 'economy_boundary_fixture'
    db.get(Army, mission.army_id).status = 'stationed'


@pytest.mark.parametrize('seconds', [0, 600])
def test_real_counterpart_economy_advances_with_one_shared_segment_then_retries_without_moving_or_recharging(seconds):
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, did, mid = boundary(operator, attacker, defender, seconds=seconds)
        with sessions.begin() as db:
            world = db.get(World, wid)
            before = physical(db, wid, mid)
            assert db.get(EconomyCheckpoint, (wid, did)).settled_us == 0
            assert settle_counterparts(db, world, world_catalog(db, world), db.get(Mission, mid), max_segments=1)
            assert 0 < db.get(EconomyCheckpoint, (wid, did)).settled_us < 12*HOUR
            assert physical(db, wid, mid) == before
            # The barrier settles the counterparty, not arbitrary world cities.
            assert db.get(EconomyCheckpoint, (wid, cid)).settled_us == 0
        previous = 0
        for _ in range(32):
            with sessions.begin() as db:
                world = db.get(World, wid)
                pending = settle_counterparts(db, world, world_catalog(db, world), db.get(Mission, mid), max_segments=1)
                settled = db.get(EconomyCheckpoint, (wid, did)).settled_us
                assert previous < settled <= 12*HOUR
                assert physical(db, wid, mid) == before
                previous = settled
            if not pending:
                break
        else:
            pytest.fail('Bounded counterpart catch-up did not drain')
        assert previous == 12*HOUR
        with sessions.begin() as db:
            world = db.get(World, wid)
            ledgers = db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid))
            assert not settle_counterparts(db, world, world_catalog(db, world), db.get(Mission, mid), max_segments=1)
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid)) == ledgers
            assert physical(db, wid, mid) == before
            retire(db, wid, mid)


def test_different_ambush_point_cannot_catch_up_hidden_target_city_from_its_future_route():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, did, mid = boundary(operator, attacker, defender, meeting=False)
        with sessions.begin() as db:
            world = db.get(World, wid)
            assert not settle_counterparts(db, world, world_catalog(db, world), db.get(Mission, mid), max_segments=1)
            assert db.get(EconomyCheckpoint, (wid, did)).settled_us == 0
            retire(db, wid, mid)


def test_future_counterpart_checkpoint_is_rejected_without_rewind_or_physical_step():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, _, did, mid = boundary(operator, attacker, defender)
        with sessions.begin() as db:
            world = db.get(World, wid)
            catalog = world_catalog(db, world)
            city = db.get(City, did)
            state, _ = settle_economy_timeline(db, world, city, catalog, 13*HOUR)
            assert state.time_us == 13*HOUR
            before = physical(db, wid, mid)
            with pytest.raises(RuntimeError, match='crossed its economy boundary'):
                settle_counterparts(db, world, catalog, db.get(Mission, mid), max_segments=1)
            assert physical(db, wid, mid) == before
            assert db.get(EconomyCheckpoint, (wid, did)).settled_us == 13*HOUR
            retire(db, wid, mid)


def test_moving_target_barrier_honors_city_cap_across_two_real_waiting_patrols():
    with player(admin=True) as operator, player() as attacker, player() as defender, player() as third:
        wid, cid, did, actor, body = setup(operator, attacker, defender)
        joined = command(third, f'/{wid}/join', {'city_name': 'Counterpart patrol city', 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
        other_id = UUID(joined.json()['result']['city_id'])
        formed = command(third, f'/{wid}/armies', {'name': 'Second actual waiting patrol'})
        assert formed.status_code == 200, formed.text
        other_army = UUID(formed.json()['result']['army_id'])
        with sessions.begin() as db:
            world = db.get(World, wid)
            catalog = world_catalog(db, world)
            target = db.get(Mission, body.target_mission_id)
            target_plan = decode(target)
            point, start = target_plan.points[1], target_plan.points[0]
            pos = db.get(CityPosition, (wid, other_id))
            pos.x, pos.y = start[0]+1, start[1]+1
            other = db.get(City, other_id)
            other.region = region((pos.x, pos.y))
            db.add(UnitStack(world_id=wid, army_id=other_army, unit='frost_riflemen', count=1, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=other_army, unit='frost_riflemen', delta=1,
                reason='counterpart_force_fixture', correlation_id=uuid4(), game_us=0))
            replan_city(db, world, other, catalog)
            target.due_us = 13*HOUR  # Delayed target boundary; no arrival/step/result is fabricated.
            first = dispatch(db, world, actor, uuid4(), body.model_copy(update={
                'x': point[0], 'y': point[1], 'patrol_seconds': 3600}))
            second = dispatch(db, world, other.account_id, uuid4(), body.model_copy(update={
                'army_id': other_army, 'x': point[0], 'y': point[1], 'expected_pair_revision': 0,
                'patrol_seconds': 3600}))
            mids = [UUID(result.result['mission_id']) for result in (first, second)]
            arrival = max(sum(decode(db.get(Mission, mid)).durations_us[:decode(db.get(Mission, mid)).turn_index])
                for mid in mids)
        at(wid, arrival)
        with sessions.begin() as db:
            world = db.get(World, wid)
            catalog = world_catalog(db, world)
            target = db.get(Mission, body.target_mission_id)
            expiry = min(db.get(InterceptionPatrol, (wid, mid)).expires_us for mid in mids)
            assert expiry > arrival
            due = arrival+(expiry-arrival)//2
            target.due_us = due
            db.get(WorldClock, wid).game_us = due
            before = {mid: physical(db, wid, mid) for mid in mids}
            owner_checkpoint = db.get(EconomyCheckpoint, (wid, did)).settled_us
            assert all(db.get(InterceptionPatrol, (wid, mid)).expires_us > due for mid in mids)
            assert settle_counterparts(db, world, catalog, target, city_limit=1)
            checkpoints = [db.get(EconomyCheckpoint, (wid, city)).settled_us for city in (cid, other_id)]
            assert sum(value == due for value in checkpoints) == 1
            assert not settle_counterparts(db, world, catalog, target, city_limit=1)
            assert all(db.get(EconomyCheckpoint, (wid, city)).settled_us == due for city in (cid, other_id))
            assert db.get(EconomyCheckpoint, (wid, did)).settled_us == owner_checkpoint
            assert target.step == 0
            for mid in mids:
                assert physical(db, wid, mid) == before[mid]
                retire(db, wid, mid)


@pytest.mark.parametrize('budget', [0, -1, True, 1.5])
def test_invalid_work_budgets_are_rejected_before_accessing_the_database(budget):
    with pytest.raises(ValueError, match='budget'):
        settle_counterparts(None, None, None, None, max_segments=budget)
