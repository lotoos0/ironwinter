"""Real moving/stationary support couriers with explicit initial boundary fixtures."""
from uuid import UUID, uuid4
from unittest.mock import patch

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.database import sessions
from app.exploration.missions import Mission
from app.logistics.supply_models import SupplyDelivery
from app.logistics.supply_service import arrivals, recipient
from app.military.models import Army, UnitLedger, UnitStack
from app.worlds.models import World
from app.worlds.service import world_catalog
from app.cities.models import City
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_city_attack_progression import new_worker_at
from tests.test_field_supply_api import params
from tests.test_field_supply_service import empty_target_rations
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_runtime import launched
from tests.test_reinforcement_permissions import change


def stationary_setup(operator, host, provider, *, couriers=1):
    wid, cid, _, _, _, _, mid, _, arrival = launched(operator, host, provider)
    armies = []
    for index in range(couriers):
        formed = command(provider, f'/{wid}/armies', {'name': 'Station courier '+str(index)})
        assert formed.status_code == 200, formed.text
        army = UUID(formed.json()['result']['army_id'])
        with sessions.begin() as db:
            db.add(UnitStack(world_id=wid, army_id=army, unit='scout_balloon', count=1, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=army, unit='scout_balloon', delta=1,
                reason='station_courier_fixture', correlation_id=uuid4(), game_us=0))
        armies.append(army)
    at(wid, arrival)
    empty_target_rations(mid)
    return wid, cid, mid, arrival, armies


@pytest.mark.parametrize('shortage', [False, True])
@pytest.mark.parametrize(('returning', 'stationary'), [(False, False), (True, False), (False, True)])
def test_actual_moving_reinforcement_courier_preserves_ownership_and_physically_returns(shortage, returning, stationary):
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, actor, _, _, _, mid, plan, arrival = launched(operator, host, provider,
            seconds=0 if returning else 3600)
        formed = command(provider, f'/{wid}/armies', {'name': 'Actual support courier'})
        assert formed.status_code == 200, formed.text
        courier_army = UUID(formed.json()['result']['army_id'])
        with sessions.begin() as db:
            db.add(UnitStack(world_id=wid, army_id=courier_army, unit='scout_balloon', count=1, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=courier_army, unit='scout_balloon', delta=1,
                reason='support_courier_fixture', correlation_id=uuid4(), game_us=0))
        if returning or stationary:
            at(wid, arrival)
        if shortage:
            empty_target_rations(mid)
        quote = provider.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params(mid, courier_army))
        assert quote.status_code == 200, quote.text
        assert quote.json()['recipient_phase'] == ('reinforcement' if stationary else 'moving')
        if not returning and not stationary:
            assert quote.json()['recipient_step'] < plan.turn_index
        with sessions() as db:
            target = db.get(Mission, mid)
            candidates = arrivals(target, world_catalog(db, db.get(World, wid)))
            assert bool(candidates) != stationary
            if not returning and not stationary:
                assert all(a.step < plan.turn_index for a in candidates)
        assert host.get(f'/api/v1/worlds/{wid}/missions/supply-quote',
            params=params(mid, courier_army)).status_code == 404
        key = uuid4()
        body = {'army_id': str(courier_army), 'recipient_id': str(mid), 'goods': {'food': 1000}}
        sent = command(provider, f'/{wid}/missions/supply', body, key)
        assert sent.status_code == 200, sent.text
        assert command(provider, f'/{wid}/missions/supply', body, key).json() == sent.json()
        delivery_id = UUID(sent.json()['result']['mission_id'])
        at(wid, quote.json()['meeting_us'])
        with sessions() as db:
            delivery = db.get(SupplyDelivery, delivery_id)
            assert delivery.recipient_kind == 'reinforce'
            assert delivery.recipient_phase == ('reinforcement' if stationary else 'moving')
            if stationary:
                assert delivery.reinforcement_expires_us == quote.json()['reinforcement_expires_us']
            assert delivery.outcome == ('delivered' if shortage else 'full')
            assert bool(delivery.accepted) == shortage
            courier = db.get(Mission, delivery_id)
            assert courier.loot.get('food', 0)+delivery.accepted.get('food', 0) == 1000
            target = db.get(Mission, mid)
            supplied = dict(target.supplies)
            assert (target.city_id, target.account_id) == (cid, actor)
            assert bool(target.return_plan) == returning
            if not returning and not stationary:
                assert target.step < plan.turn_index
        at(wid, quote.json()['meeting_us'])
        with sessions() as db:
            assert db.get(Mission, mid).supplies == supplied
        finish(wid, delivery_id)
        finish(wid, mid)
        if not returning and not stationary and not shortage:
            with sessions() as db:
                # Existing moving receipts remain valid and cannot be relabeled
                # with invented stationary provenance after this schema upgrade.
                with pytest.raises(DBAPIError, match='Courier reinforcement window is immutable'):
                    with db.begin_nested():
                        db.execute(text('UPDATE supply_deliveries SET reinforcement_arrived_us=0, '
                            'reinforcement_expires_us=1 WHERE mission_id=:mission'), {'mission': delivery_id})
                row = db.get(SupplyDelivery, delivery_id)
                assert row.reinforcement_arrived_us is None and row.reinforcement_expires_us is None
        with sessions() as db:
            assert db.get(Army, courier_army).status == 'stationed'
            assert db.get(Mission, mid).status == 'completed'


def test_stationary_support_never_offers_fictional_moving_return_rendezvous():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, _, _, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        with sessions() as db:
            world = db.get(World, wid)
            target = db.get(Mission, mid)
            assert not arrivals(target, world_catalog(db, world))
            assert recipient(db, world, db.get(City, cid), mid).id == mid
        finish(wid, mid)


@pytest.mark.parametrize('interrupt', ['recall', 'revoke'])
def test_actual_stationary_courier_misses_after_recipient_recall_or_host_revocation(interrupt):
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, _, _, _, _, mid, _, arrival = launched(operator, host, provider)
        formed = command(provider, f'/{wid}/armies', {'name': 'Interrupted station courier'})
        assert formed.status_code == 200, formed.text
        army = UUID(formed.json()['result']['army_id'])
        with sessions.begin() as db:
            db.add(UnitStack(world_id=wid, army_id=army, unit='scout_balloon', count=1, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=army, unit='scout_balloon', delta=1,
                reason='station_courier_fixture', correlation_id=uuid4(), game_us=0))
        at(wid, arrival)
        empty_target_rations(mid)
        quoted = provider.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params(mid, army))
        assert quoted.status_code == 200, quoted.text
        assert quoted.json()['recipient_phase'] == 'reinforcement'
        sent = command(provider, f'/{wid}/missions/supply', {
            'army_id': str(army), 'recipient_id': str(mid), 'goods': {'food': 1000}})
        assert sent.status_code == 200, sent.text
        courier_id = UUID(sent.json()['result']['mission_id'])
        if interrupt == 'recall':
            recalled = command(provider, f'/{wid}/missions/{mid}/recall', {})
            assert recalled.status_code == 200, recalled.text
        else:
            change(wid, host, cid, False)
        at(wid, arrival)
        at(wid, quoted.json()['meeting_us'])
        with sessions() as db:
            row = db.get(SupplyDelivery, courier_id)
            assert row.outcome == 'missed' and row.accepted == {}
            assert db.get(Mission, courier_id).loot == {'food': 1000}
        finish(wid, courier_id)
        finish(wid, mid)


def test_actual_same_time_stationary_couriers_rollback_after_handover_and_fresh_worker_retry_once():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, mid, _, armies = stationary_setup(operator, host, provider, couriers=2)
        deliveries, meetings = [], []
        for army in armies:
            quote = provider.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params(mid, army))
            assert quote.status_code == 200, quote.text
            meetings.append(quote.json()['meeting_us'])
            sent = command(provider, f'/{wid}/missions/supply', {
                'army_id': str(army), 'recipient_id': str(mid), 'goods': {'food': 1000}})
            assert sent.status_code == 200, sent.text
            deliveries.append(UUID(sent.json()['result']['mission_id']))
        assert meetings[0] == meetings[1]
        with patch('app.logistics.supply_arrival.save_stock', side_effect=RuntimeError('after-station-handover')):
            with pytest.raises(RuntimeError, match='after-station-handover'):
                at(wid, meetings[0])
        with sessions() as db:
            for delivery in deliveries:
                row = db.get(SupplyDelivery, delivery)
                assert row.outcome == 'pending' and row.accepted == {}
                assert db.get(Mission, delivery).loot == {'food': 1000}
        new_worker_at(wid, meetings[0])
        with sessions() as db:
            accepted = 0
            remaining = 0
            for delivery in deliveries:
                row = db.get(SupplyDelivery, delivery)
                assert row.outcome in {'delivered', 'full'} and row.settled_us == meetings[0]
                accepted += row.accepted.get('food', 0)
                remaining += db.get(Mission, delivery).loot.get('food', 0)
            assert accepted > 0 and accepted+remaining == 2000
            supplied = dict(db.get(Mission, mid).supplies)
        at(wid, meetings[0])
        with sessions() as db:
            assert db.get(Mission, mid).supplies == supplied
        for delivery in deliveries:
            finish(wid, delivery)
        finish(wid, mid)


def test_stationary_courier_cannot_arrive_at_or_after_exclusive_expiry():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, mid, arrival, armies = stationary_setup(operator, host, provider)
        expiry = arrival+3600_000_000
        at(wid, expiry-1)
        quote = provider.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params(mid, armies[0]))
        assert quote.status_code == 409 and quote.json()['detail'] == 'field_supply_no_rendezvous'
        at(wid, expiry)
        with sessions() as db:
            assert db.get(Mission, mid).status == 'returning'
        finish(wid, mid)
