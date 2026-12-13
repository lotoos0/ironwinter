"""HTTP escort commands with internal source, train, rail and clock fixtures."""
from uuid import UUID, uuid4

from sqlalchemy import select

from app.cities.models import Ledger
from app.database import sessions
from app.diplomacy.escort_models import EscortOrder
from app.military.models import Army
from app.worlds.models import WorldClock
from tests.test_city import command, player
from tests.test_escort_courier import force
from tests.test_escort_permissions import scenario
from tests.test_interception_paid_air import finish
from tests.test_rail_permissions import consent
from tests.test_rail_shipments import context


def test_escort_commands_stay_disabled_on_retained_rules():
    with player() as owner, player() as provider:
        wid, _, pid, _, convoy = scenario(owner, provider, enabled=False)
        try:
            base = f'/api/v1/worlds/{wid}'
            city = owner.get(base + '/city').json()
            assert city['escort_available'] is False
            assert owner.get(base + '/escorts/permissions').status_code == 409
            grant = {'convoy_mission_id': str(convoy), 'provider_city_id': str(pid), 'allowed': True}
            assert command(owner, f'/{wid}/escorts/permissions', grant).status_code == 409
            params = {'army_id': str(uuid4()), 'convoy_mission_id': str(convoy),
                      'expected_permission_id': str(uuid4())}
            assert provider.get(base + '/missions/escort-quote', params=params).status_code == 409
            result = command(provider, f'/{wid}/missions/escort',
                {**params, 'confirm_risk': True, 'expected_revision': city['clock']['revision']})
            assert result.status_code == 409 and result.json()['detail'] == 'escort_not_active'
        finally:
            finish(wid, convoy)


def test_escort_commands_bind_current_consent_and_charge_once():
    with player() as owner, player() as provider, player() as stranger:
        wid, cid, pid, _, convoy = scenario(owner, provider, orders=1)
        trips = [convoy]
        try:
            assert consent(owner, wid, pid).status_code == 200
            assert command(stranger, f'/{wid}/join', {'city_name': 'Bystander', 'faction': 'foundry'}).status_code == 200
            with sessions.begin() as db:
                world, city, catalog, _ = context(db, wid, pid)
                guard = force(db, world, city, catalog, 'freight_train', 1)
            path = f'/{wid}/escorts/permissions'
            url = '/api/v1/worlds' + path
            assert owner.get(f'/api/v1/worlds/{wid}/city').json()['escort_available']
            grant = {'convoy_mission_id': str(convoy), 'provider_city_id': str(pid), 'allowed': True}
            assert command(provider, path, grant).status_code == 404
            assert command(owner, path, {**grant, 'allowed': 1}).status_code == 422
            key = uuid4()
            accepted = command(owner, path, grant, key)
            assert accepted.status_code == 200, accepted.text
            assert command(owner, path, grant, key).json() == accepted.json()
            assert stranger.get(url + '?direction=incoming').json() == []
            assert owner.get(url + '?limit=51').status_code == 422
            assert owner.get(url).json()[0]['other_city_id'] == str(pid)
            incoming, = provider.get(url + '?direction=incoming').json()
            active = url + '?direction=incoming&active_only=true'
            assert provider.get(active).json() == [incoming]
            assert incoming['other_city_id'] == str(cid)
            assert set(incoming) == {'id', 'convoy_mission_id', 'other_city_id', 'other_city_name',
                                     'allowed', 'issued_us', 'revision'}
            params = {'army_id': str(guard), 'convoy_mission_id': str(convoy), 'expected_permission_id': incoming['id']}
            quote_url = f'/api/v1/worlds/{wid}/missions/escort-quote'
            assert stranger.get(quote_url, params=params).status_code == 404
            preview = provider.get(quote_url, params=params)
            assert preview.status_code == 200, preview.text
            assert not {'points', 'plan', 'supplies', 'convoy_army_id'} & preview.json().keys()
            dispatch = f'/{wid}/missions/escort'
            body = {**params, 'expected_revision': preview.json()['world_revision'], 'confirm_risk': True}
            assert command(provider, dispatch, {**body, 'confirm_risk': False}).status_code == 422
            assert command(provider, dispatch, {**body, 'cost': {}}).status_code == 422
            assert provider.post('/api/v1/worlds' + dispatch, json=body,
                headers={'Idempotency-Key': str(uuid4()), 'x-csrf-token': 'invalid'}).status_code == 403
            assert command(owner, path, {**grant, 'allowed': False}).status_code == 200
            assert provider.get(active).json() == []
            assert provider.get(quote_url, params=params).status_code == 404
            renewed = command(owner, path, grant).json()
            assert command(provider, dispatch, body).status_code == 409
            assert provider.get(quote_url, params=params).status_code == 409
            with sessions() as db:
                body['expected_revision'] = db.get(WorldClock, wid).revision
                assert db.get(Army, guard).status == 'stationed'
            assert command(provider, dispatch, body).json()['detail'] == 'escort_permission_changed'
            params['expected_permission_id'] = renewed['result']['permission_id']
            quote = provider.get(quote_url, params=params).json()
            body.update(params, expected_revision=quote['world_revision'])
            key = uuid4()
            sent = command(provider, dispatch, body, key)
            assert sent.status_code == 200, sent.text
            mid = UUID(sent.json()['result']['mission_id'])
            trips.append(mid)
            assert command(provider, dispatch, body, key).json() == sent.json()
            assert provider.get(quote_url, params=params).json()['detail'] == 'escort_order_capacity'
            with sessions() as db:
                order = db.get(EscortOrder, (wid, mid))
                assert str(order.permission_id) == params['expected_permission_id']
                assert db.get(Army, guard).status == 'deployed'
                charges = list(db.execute(select(Ledger.resource, Ledger.delta).where(
                    Ledger.world_id == wid, Ledger.correlation_id == mid, Ledger.reason == 'mission_supply_reservation')))
                assert sorted(charges) == sorted((r, -v) for r, v in quote['cost'].items() if v)
            finish(wid, convoy)
            assert provider.get(active).json() == []
            assert provider.get(url + '?direction=incoming').json()[0]['allowed']
        finally:
            for trip in reversed(trips):
                finish(wid, trip)
