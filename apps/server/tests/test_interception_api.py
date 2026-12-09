"""Authenticated source-gated API with actual native fog/orders/worker encounters."""
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.cities.models import City, Ledger
from app.database import sessions
from app.diplomacy.interception_models import InterceptionOrder
from app.diplomacy.protection import party
from app.exploration.geography import region
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army
from app.main import app
from app.security import origin
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_combat import battle_setup
from tests.test_interception_dispatch import setup, snapshot
from tests.test_interception_runtime import complete


def params(body):
    return {k: str(v) if isinstance(v, UUID) else v for k, v in body.model_dump().items()
        if k in {'army_id', 'target_mission_id', 'x', 'y', 'patrol_seconds'}}


def public_quote(owner, wid, body):
    response = owner.get(f'/api/v1/worlds/{wid}/missions/interception-quote', params=params(body))
    assert response.status_code == 200, response.text
    return response.json()


def empty_point(db, wid, body):
    target = db.get(Mission, body.target_mission_id)
    route = decode(target).points
    observed = route[target.step]
    point = next((observed[0], y) for y in (observed[1]+1, observed[1]-1)
        if 0 <= y < 256 and (observed[0], y) not in route)
    return body.model_copy(update={'x': point[0], 'y': point[1]})


def test_visible_contacts_and_owned_quote_are_read_only_and_never_expose_target_route_army_or_cargo():
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, cid, _, _, body = setup(operator, owner, enemy)
        with sessions() as db:
            body = empty_point(db, wid, body)
            before = snapshot(db, wid, cid, body.army_id)
        contacts = owner.get(f'/api/v1/worlds/{wid}/formations')
        assert contacts.status_code == 200, contacts.text
        data = contacts.json()
        assert not data['catching_up'] and len(data['contacts']) == 1
        contact = data['contacts'][0]
        assert contact['mission_id'] == str(body.target_mission_id)
        assert set(contact) == {'mission_id', 'city_id', 'city_name', 'position', 'observed_us'}
        q = public_quote(owner, wid, body)
        assert q['observed_target'] == contact['position'] and q['target'] != contact['position']
        assert q['pair_revision'] == 3 and q['patrol_seconds'] == 600
        assert q['army_id'] == str(body.army_id) and q['duration_us'] > q['outward_us']
        assert not {'target_army_id', 'account_id', 'target_account_id', 'target_due_us', 'target_step',
            'target_route', 'plan', 'supplies', 'equipment', 'units'} & set(q)
        with sessions() as db:
            assert snapshot(db, wid, cid, body.army_id) == before
        city = owner.get(f'/api/v1/worlds/{wid}/city').json()
        assert city['interception_available'] and city['interception_rules']['algorithm'] == 'interception-1'
        assert enemy.get(f'/api/v1/worlds/{wid}/missions/interception-quote', params=params(body)).status_code == 404


def test_actual_http_dispatch_receipt_replays_after_return_and_incoming_ambush_remains_hidden():
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, cid, _, _, body = setup(operator, owner, enemy)
        with sessions() as db:
            body = empty_point(db, wid, body)
        q = public_quote(owner, wid, body)
        payload = {**body.model_dump(mode='json'), 'expected_revision': q['world_revision']}
        key = uuid4()
        sent = command(owner, f'/{wid}/missions/interception', payload, key)
        assert sent.status_code == 200, sent.text
        mid = UUID(sent.json()['result']['mission_id'])
        assert command(owner, f'/{wid}/missions/interception', payload, key).json() == sent.json()
        changed = command(owner, f'/{wid}/missions/interception', {**payload, 'patrol_seconds': 0}, key)
        assert changed.status_code == 409 and changed.json()['detail'] == 'idempotency_conflict'
        assert enemy.get(f'/api/v1/worlds/{wid}/interceptions', params={'direction': 'incoming'}).json() == []
        assert enemy.get(f'/api/v1/worlds/{wid}/interceptions').json() == []
        outgoing = owner.get(f'/api/v1/worlds/{wid}/interceptions').json()
        assert len(outgoing) == 1 and outgoing[0]['id'] == str(mid) and outgoing[0]['phase'] == 'outbound'
        assert outgoing[0]['target_mission_id'] == str(body.target_mission_id)
        assert outgoing[0]['patrol_seconds'] == 600 and outgoing[0]['battle_id'] is None
        with sessions() as db:
            assert db.get(Army, body.army_id).status == 'deployed'
            entries = dict(db.execute(select(Ledger.resource, Ledger.delta).where(
                Ledger.world_id == wid, Ledger.correlation_id == mid, Ledger.reason == 'mission_supply_reservation')).all())
            assert entries == {r: -cost for r, cost in q['cost'].items() if cost}
            assert party(db, db.get(World, wid), db.get(City, cid), world_catalog(db, db.get(World, wid))).protection.forfeited_us == 0
        complete(wid, mid)
        history = owner.get(f'/api/v1/worlds/{wid}/interceptions', params={'limit': 1}).json()
        assert history[0]['phase'] == 'completed' and history[0]['resolution'] == 'missed'
        assert history[0]['closed_us'] == history[0]['expires_us']
        assert command(owner, f'/{wid}/missions/interception', payload, key).json() == sent.json()
        assert owner.get(f'/api/v1/worlds/{wid}/interceptions', params={'offset': 1, 'limit': 1}).json() == []
        assert enemy.get(f'/api/v1/worlds/{wid}/interceptions', params={'direction': 'incoming'}).json() == []
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(InterceptionOrder).where(InterceptionOrder.world_id == wid)) == 1


def test_incoming_history_exists_only_after_real_battle_and_has_only_own_report_and_known_battle_point():
    with player(admin=True) as operator, player() as owner, player() as enemy, player() as outsider:
        wid, _, _, mid, target, due = battle_setup(operator, owner, enemy)
        assert enemy.get(f'/api/v1/worlds/{wid}/interceptions', params={'direction': 'incoming'}).json() == []
        assert outsider.get(f'/api/v1/worlds/{wid}/interceptions').status_code == 404
        at(wid, due)
        out = owner.get(f'/api/v1/worlds/{wid}/interceptions').json()[0]
        incoming = enemy.get(f'/api/v1/worlds/{wid}/interceptions', params={'direction': 'incoming'}).json()[0]
        assert out['battle_result'] == 'victory' and incoming['battle_result'] == 'defeat'
        assert incoming['mission_id'] == str(target) and incoming['id'] == incoming['battle_id']
        assert incoming['id'] != str(mid) and incoming['battle_id'] != out['battle_id']
        assert incoming['position'] == out['position'] and incoming['closed_us'] == due
        for field in ('issued_us', 'patrol_seconds', 'arrived_us', 'expires_us', 'observed_target', 'target_mission_id', 'phase'):
            assert incoming[field] is None
        assert not {'army_id', 'account_id', 'target_army_id', 'target_account_id', 'supplies', 'target_route', 'cargo'} & set(incoming)
        assert enemy.get(f'/api/v1/worlds/{wid}/reports/{incoming["battle_id"]}/replay').json()['matches']
        assert enemy.get(f'/api/v1/worlds/{wid}/reports/{out["battle_id"]}').status_code == 404
        assert owner.get(f'/api/v1/worlds/{wid}/interceptions', params={'direction': 'incoming'}).json() == []
        for values in [{'direction': 'all'}, {'offset': -1}, {'limit': 51}]:
            assert owner.get(f'/api/v1/worlds/{wid}/interceptions', params=values).status_code == 422
        complete(wid, mid)


def test_strict_confirmation_origin_csrf_and_stale_revisions_never_accept_an_unconfirmed_action():
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, cid, _, _, body = setup(operator, owner, enemy)
        payload = body.model_dump(mode='json')
        path = f'/api/v1/worlds/{wid}/missions/interception'
        with TestClient(app, base_url=origin, headers={'origin': origin}) as visitor:
            assert visitor.get(f'/api/v1/worlds/{wid}/formations').status_code == 401
            assert visitor.post(path, json=payload, headers={'Idempotency-Key': str(uuid4())}).status_code == 401
        for headers in [{'x-csrf-token': ''}, {'origin': 'https://invalid.example'}]:
            denied = owner.post(path, json=payload, headers={'Idempotency-Key': str(uuid4()), **headers})
            assert denied.status_code == 403
        for field, value in [('confirm_losses', False), ('confirm_losses', 1), ('confirm_losses', 'true'),
                             ('patrol_seconds', True), ('x', True), ('y', 1.5), ('expected_revision', True),
                             ('expected_pair_revision', True), ('target_army_id', str(uuid4()))]:
            assert command(owner, f'/{wid}/missions/interception', {**payload, field: value}).status_code == 422
        for data, status, detail in [({'expected_revision': 0}, 409, 'revision_conflict'),
                             ({'expected_pair_revision': 2}, 409, 'diplomatic_state_conflict'),
                             ({'patrol_seconds': 3601}, 422, 'interception_patrol_bounds')]:
            denied = command(owner, f'/{wid}/missions/interception', {**payload, **data})
            assert denied.status_code == status and denied.json()['detail'] == detail
        for data in [{'width': 33}, {'height': 0}, {'x': 256}, {'limit': 51}]:
            assert owner.get(f'/api/v1/worlds/{wid}/formations', params=data).status_code == 422
        with sessions() as db:
            assert db.get(Army, body.army_id).status == 'stationed'
            assert db.scalar(select(func.count()).select_from(InterceptionOrder).where(InterceptionOrder.world_id == wid)) == 0


def test_legacy_world_reports_inactive_and_does_not_expose_or_accept_any_interception_surface():
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, _, _, _, body = setup(operator, owner, enemy, enabled=False)
        city = owner.get(f'/api/v1/worlds/{wid}/city').json()
        assert city['interception_available'] is False and city['interception_rules'] is None
        for path, query in [('formations', {}), ('interceptions', {}), ('missions/interception-quote', params(body))]:
            response = owner.get(f'/api/v1/worlds/{wid}/{path}', params=query)
            assert response.status_code == 409 and response.json()['detail'] == 'interception_not_active'
        denied = command(owner, f'/{wid}/missions/interception', body.model_dump(mode='json'))
        assert denied.status_code == 409 and denied.json()['detail'] == 'interception_not_active'


def test_cached_quote_and_remembered_contact_cannot_authorize_a_now_hidden_target():
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, cid, _, _, body = setup(operator, owner, enemy)
        public_quote(owner, wid, body)
        with sessions.begin() as db:
            pos = db.get(CityPosition, (wid, cid))
            pos.x, pos.y = 0, 0  # Explicit sight/geometry boundary, not a quoted permission flag.
            db.get(City, cid).region = region((0, 0))
        contacts = owner.get(f'/api/v1/worlds/{wid}/formations').json()
        assert contacts['contacts'] == []
        quote = owner.get(f'/api/v1/worlds/{wid}/missions/interception-quote', params=params(body))
        assert quote.status_code == 404 and quote.json()['detail'] == 'interception_target_not_found'
        denied = command(owner, f'/{wid}/missions/interception', body.model_dump(mode='json'))
        assert denied.status_code == 404 and denied.json()['detail'] == 'interception_target_not_found'
        with sessions() as db:
            assert db.get(Army, body.army_id).status == 'stationed'
            assert db.scalar(select(func.count()).select_from(InterceptionOrder).where(InterceptionOrder.world_id == wid)) == 0
