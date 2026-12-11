"""Real reinforcement approach, bounded stationary window and physical return.

Source/seed46/initial force/contact/monotonic clock are explicit fixtures.
No movement, arrival result or combat outcome is mocked.
"""
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.cities.models import City
from app.combat.models import Battle
from app.database import sessions
from app.diplomacy import reinforcement_dispatch as dispatch
from app.diplomacy.reinforcement_models import ReinforcementOrder, ReinforcementStation
from app.diplomacy.reinforcements import require_defense_integration
from app.economy.engine import FACTOR
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import save_stock, stock_state
from app.exploration.missions import Mission
from app.military.models import Army, UnitLedger, UnitStack
from app.worlds.models import World
from app.worlds.service import execute_command, visible_world, world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_city_attack_progression import new_worker_at
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_dispatch import scenario
from tests.test_reinforcement_permissions import change
from tests.test_relations_api import act


def send(wid, actor, body, key):
    with sessions() as db:
        return execute_command(db, actor, key, ['reinforcement', str(wid), body.model_dump(mode='json')],
            lambda: dispatch.dispatch(db, visible_world(db, wid, actor, lock=True), actor, key, body))


def launched(operator, host, provider, seconds=3600, *, force=5, recipient_faction='foundry'):
    wid, cid, actor, body = scenario(operator, host, provider, force=force, recipient_faction=recipient_faction)
    body = body.model_copy(update={'station_seconds': seconds})
    key = uuid4()
    accepted = send(wid, actor, body, key)
    mid = UUID(accepted.result['mission_id'])
    with sessions() as db:
        trip = db.get(Mission, mid)
        plan = decode(trip)
        arrival = trip.started_us+sum(plan.durations_us[:plan.turn_index])
    return wid, cid, actor, body, key, accepted, mid, plan, arrival


@pytest.mark.parametrize('seconds', [0, 3600])
def test_native_arrival_exclusive_window_expiry_fresh_worker_return_and_exact_original_receipt(seconds):
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, actor, body, key, accepted, mid, plan, arrival = launched(operator, host, provider, seconds)
        assert send(wid, actor, body, key) == accepted
        at(wid, arrival-1)
        approach = next(row for row in provider.get(f'/api/v1/worlds/{wid}/missions').json() if row['id'] == str(mid))
        assert approach['reinforcement'] == {'phase': 'approach', 'arrived_us': None,
            'expires_us': None, 'closed_us': None, 'outcome': None}
        assert all(row['id'] != str(mid) for row in host.get(f'/api/v1/worlds/{wid}/missions').json())
        with sessions() as db:
            assert db.get(ReinforcementStation, (wid, mid)).arrived_us is None
            assert db.get(Mission, mid).step < plan.turn_index
        at(wid, arrival)
        arrived = next(row for row in provider.get(f'/api/v1/worlds/{wid}/missions').json() if row['id'] == str(mid))
        assert arrived['reinforcement']['phase'] == ('station' if seconds else 'returning')
        assert arrived['reinforcement']['arrived_us'] == arrival
        assert arrived['reinforcement']['expires_us'] == arrival+seconds*1000000
        if seconds:
            assert arrived['return_us'] is None
            assert arrived['position'] == arrived['target']
        with sessions() as db:
            trip, station = db.get(Mission, mid), db.get(ReinforcementStation, (wid, mid))
            assert station.arrived_us == arrival and station.expires_us == arrival+seconds*1000000
            fingerprint = trip.plan_hash
            if seconds:
                assert trip.step == plan.turn_index and trip.status == 'outbound'
                carried = dict(trip.supplies)
                rate = stock_state(trip, plan).food_rate
        if seconds:
            at(wid, arrival+seconds*1000000-1)
            with sessions() as db:
                assert db.get(Mission, mid).step == plan.turn_index
                assert db.get(ReinforcementStation, (wid, mid)).closed_us is None
            new_worker_at(wid, arrival+seconds*1000000)
            with sessions() as db:
                assert db.get(Mission, mid).supplies['food'] == carried['food']-rate*seconds*1000000*FACTOR
        with sessions() as db:
            trip, station = db.get(Mission, mid), db.get(ReinforcementStation, (wid, mid))
            assert station.outcome == 'expired' and station.closed_us == station.expires_us
            assert trip.status == 'returning' and trip.recall_requested_us is None
            assert trip.plan_hash == fingerprint and decode(trip).points[-1] == plan.points[0]
        finish(wid, mid)
        assert send(wid, actor, body, key) == accepted
        completed = next(row for row in provider.get(f'/api/v1/worlds/{wid}/missions').json() if row['id'] == str(mid))
        assert completed['reinforcement']['phase'] == 'completed'
        assert completed['reinforcement']['closed_us'] == arrival+seconds*1000000
        assert completed['reinforcement']['outcome'] == 'expired'
        with sessions() as db:
            trip = db.get(Mission, mid)
            assert trip.status == 'completed' and db.get(Army, trip.army_id).status == 'stationed'
            assert (trip.city_id, trip.account_id) == (cid, actor)
            assert db.scalar(select(func.count()).select_from(ReinforcementOrder).where(ReinforcementOrder.world_id == wid)) == 1


@pytest.mark.parametrize('action', ['recall', 'revoke', 'war'])
@pytest.mark.parametrize('arrived', [False, True], ids=['approach', 'station'])
def test_real_owner_recall_or_host_rights_change_returns_without_teleport_or_owner_substitution(action, arrived):
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, actor, body, _, _, mid, plan, arrival = launched(operator, host, provider)
        with sessions() as db:
            first = db.get(Mission, mid).due_us
        cut = arrival+123000000 if arrived else first//2
        at(wid, cut)
        with sessions() as db:
            trip = db.get(Mission, mid)
            before, rate = dict(trip.supplies), stock_state(trip, plan).food_rate
        if action == 'recall':
            recalled = command(provider, f'/{wid}/missions/{mid}/recall', {})
            assert recalled.status_code == 200, recalled.text
        elif action == 'revoke':
            change(wid, host, cid, False)
        else:
            assert act(host, wid, cid, 'declare_war', 0).status_code == 200
        if arrived:
            at(wid, cut)
        else:
            with sessions() as db:
                assert db.get(Mission, mid).step == 0
                assert db.get(ReinforcementStation, (wid, mid)).closed_us is None
            at(wid, first)
        with sessions() as db:
            trip, station = db.get(Mission, mid), db.get(ReinforcementStation, (wid, mid))
            assert trip.status == 'returning' and decode(trip).points[-1] == plan.points[0]
            assert station.outcome == ('recalled' if action == 'recall' else 'blocked')
            assert station.closed_us == (cut if arrived else first)
            assert station.arrived_us == (arrival if arrived else None)
            assert (trip.recall_requested_us is not None) is (action == 'recall')
            if arrived:
                assert station.expires_us == arrival+3600000000
                assert trip.supplies['food'] == before['food']-rate*123000000*FACTOR
        finish(wid, mid)


def test_native_window_cannot_be_forged_extended_deleted_or_reopened_and_defense_fails_closed():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        with sessions() as db:
            with pytest.raises(DBAPIError):
                db.execute(text('UPDATE reinforcement_stations SET arrived_us=0,expires_us=3600000000 '
                    'WHERE world_id=:world AND mission_id=:mission'), {'world': wid, 'mission': mid})
            db.rollback()
        at(wid, arrival)
        with sessions() as db:
            world = db.get(World, wid)
            catalog, recipient = world_catalog(db, world), db.get(City, body.recipient_city_id)
            with pytest.raises(RuntimeError, match='Multi-owner reinforcement defense'):
                require_defense_integration(db, world, catalog, recipient, arrival)
            from app.logistics.supply_service import recipient as supply_recipient
            from fastapi import HTTPException
            assert supply_recipient(db, world, db.get(City, db.get(Mission, mid).city_id), mid).id == mid
            with pytest.raises(HTTPException) as unavailable:
                supply_recipient(db, world, recipient, mid)
            assert unavailable.value.status_code == 404
            require_defense_integration(db, world, catalog, recipient, arrival+3600000000)
        for statement in ['UPDATE reinforcement_stations SET expires_us=expires_us+1', 'DELETE FROM reinforcement_stations']:
            with sessions() as db:
                with pytest.raises(DBAPIError):
                    db.execute(text(statement+' WHERE world_id=:world AND mission_id=:mission'), {'world': wid, 'mission': mid})
                db.rollback()
        finish(wid, mid)
        with sessions() as db:
            with pytest.raises(DBAPIError):
                db.execute(text("UPDATE reinforcement_stations SET outcome='recalled' WHERE world_id=:world AND mission_id=:mission"),
                    {'world': wid, 'mission': mid})
            db.rollback()


def test_actual_station_starvation_destroys_last_troop_once_without_inventing_a_battle():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, _, _, _, mid, plan, arrival = launched(operator, host, provider, force=1)
        at(wid, arrival)
        with sessions.begin() as db:
            db.scalar(select(World).where(World.id == wid).with_for_update())
            trip = db.get(Mission, mid)
            army_id = trip.army_id
            stock = stock_state(trip, plan)
            # Explicit shortage boundary: account for discarded carried food,
            # then let actual hourly hunger attrition determine survival.
            stock.abandoned['food'] = stock.abandoned.get('food', 0)+trip.supplies['food']
            trip.supplies = {**trip.supplies, 'food': 0}
            save_stock(trip, stock)
        at(wid, arrival+3600000000)
        at(wid, arrival+3600000000)
        with sessions() as db:
            assert db.get(Mission, mid).status == 'completed'
            assert db.get(ReinforcementStation, (wid, mid)).outcome == 'lost'
            assert db.get(Army, army_id).status == 'stationed'
            assert db.get(UnitStack, (wid, army_id, 'frost_riflemen')).count == 0
            assert db.scalar(select(func.sum(UnitLedger.delta)).where(UnitLedger.world_id == wid,
                UnitLedger.correlation_id == mid, UnitLedger.delta < 0)) == -1
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
