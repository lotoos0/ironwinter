"""Real authenticated reinforcement HTTP with explicit initial scenario boundaries."""
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.cities.models import Balance, Ledger
from app.database import sessions
from app.diplomacy.reinforcement_models import ReinforcementOrder, ReinforcementPermit
from app.exploration.missions import Mission
from app.main import app
from app.military.models import Army
from app.worlds.models import WorldClock
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_dispatch import scenario
from tests.test_reinforcement_permissions import boundary


def quote_params(body):
    return {'army_id': str(body.army_id), 'recipient_city_id': str(body.recipient_city_id),
        'expected_permission_id': str(body.expected_permission_id), 'station_seconds': body.station_seconds}


def snapshot(wid, cid, army):
    with sessions() as db:
        return (db.get(WorldClock, wid).revision, db.get(Army, army).status,
            dict(db.execute(select(Balance.resource, Balance.amount).where(Balance.world_id == wid,
                Balance.city_id == cid)).all()), db.scalar(select(func.count()).select_from(Mission).where(Mission.world_id == wid)),
            db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid)))


def test_actual_http_quote_dispatch_recipient_dismissal_and_physical_return_with_private_reads():
    with player(admin=True) as operator, player() as host, player() as provider, player() as stranger:
        wid, cid, _, body = scenario(operator, host, provider)
        joined = command(stranger, f'/{wid}/join', {'city_name': 'Unrelated reinforcement reader', 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
        path = f'/api/v1/worlds/{wid}'
        city = provider.get(path+'/city').json()
        assert city['reinforcement_available'] and city['reinforcement_rules']['maximum_station_seconds'] == 3600
        issued = host.get(path+'/reinforcements/permissions').json()
        received = provider.get(path+'/reinforcements/permissions', params={'direction':'incoming'}).json()
        assert len(issued) == len(received) == 1
        assert issued[0]['other_city_id'] == str(cid) and received[0]['other_city_id'] == str(body.recipient_city_id)
        assert issued[0]['id'] == received[0]['id'] == str(body.expected_permission_id)
        assert stranger.get(path+'/reinforcements/permissions', params={'direction':'incoming'}).json() == []
        before = snapshot(wid, cid, body.army_id)
        hidden = quote_params(body)
        hidden['recipient_city_id'] = joined.json()['result']['city_id']
        assert provider.get(path+'/missions/reinforcement-quote', params=hidden).status_code == 404
        quote = provider.get(path+'/missions/reinforcement-quote', params=quote_params(body))
        assert quote.status_code == 200, quote.text
        assert quote.json()['permission_id'] == str(body.expected_permission_id)
        assert quote.json()['station_seconds'] == 3600 and quote.json()['cost']['food'] > 0
        assert snapshot(wid, cid, body.army_id) == before
        key = uuid4()
        payload = body.model_dump(mode='json')
        payload['expected_revision'] = quote.json()['world_revision']
        assert command(provider, f'/{wid}/missions/reinforcement', {**payload, 'confirm_risk':False}).status_code == 422
        assert snapshot(wid, cid, body.army_id) == before
        sent = command(provider, f'/{wid}/missions/reinforcement', payload, key)
        assert sent.status_code == 200, sent.text
        assert command(provider, f'/{wid}/missions/reinforcement', payload, key).json() == sent.json()
        mid = UUID(sent.json()['result']['mission_id'])
        incoming = host.get(path+'/reinforcements', params={'direction':'incoming','limit':1}).json()
        assert len(incoming) == 1 and incoming[0]['mission_id'] == str(mid) and incoming[0]['dismissible']
        assert incoming[0]['phase'] == 'approach'
        assert not {'supplies', 'units', 'commander', 'army_id', 'plan', 'position', 'return_us'} & incoming[0].keys()
        assert stranger.get(path+'/reinforcements', params={'direction':'incoming','limit':1}).json() == []
        assert not provider.get(path+'/reinforcements').json()[0]['dismissible']
        assert command(provider, f'/{wid}/reinforcements/{mid}/dismiss', {}).status_code == 404
        with sessions() as db:
            mission = db.get(Mission, mid)
            arrival = mission.started_us+sum(mission.plan['durations_us'][:mission.plan['turn_index']])
        at(wid, arrival)
        held = host.get(path+'/reinforcements', params={'direction':'incoming'}).json()[0]
        assert held['phase'] == 'station' and held['arrived_us'] == arrival and held['dismissible']
        dismissal_key = uuid4()
        dismissed = command(host, f'/{wid}/reinforcements/{mid}/dismiss', {}, dismissal_key)
        assert dismissed.status_code == 200, dismissed.text
        assert command(host, f'/{wid}/reinforcements/{mid}/dismiss', {}, dismissal_key).json() == dismissed.json()
        at(wid, arrival)
        returning = host.get(path+'/reinforcements', params={'direction':'incoming'}).json()[0]
        assert returning['phase'] == 'returning' and returning['outcome'] == 'dismissed' and not returning['dismissible']
        assert returning['dismissal_requested_us'] == arrival
        with sessions() as db:
            assert db.get(Mission, mid).recall_requested_us is None
        finish(wid, mid)
        assert command(provider, f'/{wid}/missions/reinforcement', payload, key).json() == sent.json()
        completed = host.get(path+'/reinforcements', params={'direction':'incoming'}).json()[0]
        assert completed['phase'] == 'completed' and completed['outcome'] == 'dismissed'
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(ReinforcementOrder).where(ReinforcementOrder.world_id == wid)) == 1


def test_http_consent_strict_csrf_latest_revocation_idempotence_and_stale_quote():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, _, body = scenario(operator, host, provider)
        path = f'/api/v1/worlds/{wid}'
        with TestClient(app) as anonymous:
            assert anonymous.get(path+'/reinforcements').status_code == 401
            assert anonymous.get(path+'/reinforcements/permissions').status_code == 401
        denied = host.post(path+'/reinforcements/permissions', json={'provider_city_id':str(cid),'allowed':False},
            headers={'Idempotency-Key':str(uuid4()), 'X-CSRF-Token':'invalid'})
        assert denied.status_code == 403
        assert command(host, f'/{wid}/reinforcements/permissions', {'provider_city_id':str(cid),'allowed':1}).status_code == 422
        assert host.get(path+'/reinforcements', params={'limit':51}).status_code == 422
        assert host.get(path+'/reinforcements/permissions', params={'offset':-1}).status_code == 422
        key = uuid4()
        revoke_body = {'provider_city_id':str(cid), 'allowed':False}
        revoked = command(host, f'/{wid}/reinforcements/permissions', revoke_body, key)
        assert revoked.status_code == 200, revoked.text
        assert command(host, f'/{wid}/reinforcements/permissions', revoke_body, key).json() == revoked.json()
        latest = provider.get(path+'/reinforcements/permissions', params={'direction':'incoming'}).json()
        assert len(latest) == 1 and not latest[0]['allowed']
        assert provider.get(path+'/missions/reinforcement-quote', params=quote_params(body)).status_code == 409
        restored = command(host, f'/{wid}/reinforcements/permissions', {'provider_city_id':str(cid),'allowed':True})
        assert restored.status_code == 200, restored.text
        stale = provider.get(path+'/missions/reinforcement-quote', params=quote_params(body))
        assert stale.status_code == 409 and stale.json()['detail'] == 'reinforcement_permission_changed'
        assert command(host, f'/{wid}/reinforcements/permissions', revoke_body, key).json() == revoked.json()
        assert provider.get(path+'/reinforcements/permissions', params={'direction':'incoming'}).json()[0]['allowed']
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(ReinforcementPermit).where(ReinforcementPermit.world_id == wid)) == 3


def test_http_legacy_gate_and_unknown_ids_do_not_deploy_or_charge():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, ids = boundary(operator, host, provider, enabled=False)
        path = f'/api/v1/worlds/{wid}'
        assert host.get(path+'/reinforcements/permissions').status_code == 409
        city = host.get(path+'/city').json()
        assert not city['reinforcement_available'] and city['reinforcement_rules'] is None
        assert host.get(path+'/reinforcements').status_code == 409
        denied = command(host, f'/{wid}/reinforcements/permissions', {'provider_city_id':str(ids[1]),'allowed':True})
        assert denied.status_code == 409 and denied.json()['detail'] == 'reinforcement_not_active'
