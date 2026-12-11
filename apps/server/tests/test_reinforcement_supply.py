"""Real moving support couriers; explicit source/forces/contact/shortage fixtures.

Stationary support remains separately gated until native window integration.
"""
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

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
from tests.test_field_supply_api import params
from tests.test_field_supply_service import empty_target_rations
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_runtime import launched


@pytest.mark.parametrize('shortage', [False, True])
@pytest.mark.parametrize('returning', [False, True])
def test_actual_moving_reinforcement_courier_preserves_ownership_and_physically_returns(shortage, returning):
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
        if returning:
            at(wid, arrival)
        if shortage:
            empty_target_rations(mid)
        quote = provider.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params(mid, courier_army))
        assert quote.status_code == 200, quote.text
        assert quote.json()['recipient_phase'] == 'moving'
        if not returning:
            assert quote.json()['recipient_step'] < plan.turn_index
        with sessions() as db:
            target = db.get(Mission, mid)
            candidates = arrivals(target, world_catalog(db, db.get(World, wid)))
            assert candidates
            if not returning:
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
            assert delivery.recipient_kind == 'reinforce' and delivery.recipient_phase == 'moving'
            assert delivery.outcome == ('delivered' if shortage else 'full')
            assert bool(delivery.accepted) == shortage
            courier = db.get(Mission, delivery_id)
            assert courier.loot.get('food', 0)+delivery.accepted.get('food', 0) == 1000
            target = db.get(Mission, mid)
            supplied = dict(target.supplies)
            assert (target.city_id, target.account_id) == (cid, actor)
            assert bool(target.return_plan) == returning
            if not returning:
                assert target.step < plan.turn_index
        at(wid, quote.json()['meeting_us'])
        with sessions() as db:
            assert db.get(Mission, mid).supplies == supplied
        finish(wid, delivery_id)
        finish(wid, mid)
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
            with pytest.raises(HTTPException) as unavailable:
                recipient(db, world, db.get(City, cid), mid)
            assert unavailable.value.detail == 'reinforcement_supply_not_active'
        finish(wid, mid)
