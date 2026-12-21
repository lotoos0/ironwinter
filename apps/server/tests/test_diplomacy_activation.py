"""Explicit political/city-combat previews keep old bindings and default intact."""
import json
import subprocess
import sys
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.admin.models import AdminAudit
from app.content import catalog_id, load_catalog
from app.database import sessions
from app.diplomacy.protection_models import ProtectionAnchor
from app.worlds.models import World
from tests.test_city import admin_command, command, player

DIPLOMACY = 'c509fbcd8650dbaed1c1a0cc68ae2ff30fee74df231e623942bc6b9a72603f3a'
CITY_COMBAT = '0c6f0c19f8087c57048d0a63d1a9f23688cc983fbd378c5c86e188c6d9d24fd1'
CAPTURE = '7dd753d01685a4429b9378dfa1119816d374397fc80b2e8b960455f520efad3e'
INTERCEPTION = '90197a69882c2a7deb0bc5e488d7364e6d33cd4490ae688346547c974ac757db'
DEFAULT = '9918fb2752e4b0f5bbb761c330a4555cb20a6bfa7db2d3931da3c2494da4f9dc'
ALLIANCE = '16b87b7af0497861be0c4d26f3c438a2f4a71d11521d341b1782e02a1cb34147'
SUPPORT = '51a14414d5d69421bf110ff14510f87a474c051ec1f757763b2bf7988626160c'
HOUR_US = 3600 * 1000000


@pytest.mark.parametrize('speed', [1, 5, 10])
@pytest.mark.parametrize('ruleset,binding,combat', [('diplomacy-1', DIPLOMACY, False),
                                                ('city-combat-1', CITY_COMBAT, True),
                                                ('commander-capture-1', CAPTURE, True),
                                                ('interception-1', INTERCEPTION, True)])
def test_actual_diplomacy_selection_join_protection_and_all_retained_worlds(speed, ruleset, binding, combat):
    assert catalog_id(load_catalog(ruleset)) == binding
    with sessions() as db:
        retained = dict(db.execute(select(World.id, World.catalog_id)).all())
    with player(admin=True) as operator, player() as ordinary:
        body = {'name': 'Explicit diplomatic preview', 'mode': 'public', 'speed': speed,
                'ruleset': ruleset, 'reason': 'Verify actual explicit preview activation'}
        assert admin_command(ordinary, '/worlds', body).status_code == 403
        key = uuid4()
        created = admin_command(operator, '/worlds', body, key)
        assert created.status_code == 201, created.text
        assert admin_command(operator, '/worlds', body, key).json() == created.json()
        wid = UUID(created.json()['world_id'])
        joined = command(ordinary, f'/{wid}/join', {'city_name': 'Ordinary Diplomatic City', 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
        city = ordinary.get(f'/api/v1/worlds/{wid}/city').json()
        assert city['diplomacy_available'] and city['clock']['speed'] == speed
        assert city['city_combat_available'] is combat
        assert city['city_combat_rules'] == (load_catalog(ruleset).city_combat.model_dump() if combat else None)
        captures = load_catalog(ruleset).commander_capture
        assert city['commander_capture_available'] is (captures is not None)
        assert city['commander_capture_rules'] == (captures.model_dump() if captures else None)
        interception = load_catalog(ruleset).interception
        assert city['interception_available'] is (interception is not None)
        assert city['interception_rules'] == (interception.model_dump() if interception else None)
        for direction in ['outgoing', 'incoming']:
            history = ordinary.get(f'/api/v1/worlds/{wid}/interceptions', params={'direction': direction})
            assert history.status_code == (200 if interception else 409)
            if interception:
                assert history.json() == []
        for direction in ['owned', 'held']:
            history = ordinary.get(f'/api/v1/worlds/{wid}/commanders/captures', params={'direction': direction})
            if captures:
                assert history.status_code == 200 and history.json() == []
            else:
                assert history.status_code == 409 and history.json()['detail'] == 'commander_capture_not_active'
        assert city['diplomacy_rules'] == load_catalog('diplomacy-1').diplomacy.model_dump()
        assert city['field_supply_available'] and city['rail_available']
        protection = ordinary.get(f'/api/v1/worlds/{wid}/diplomacy/protection').json()
        assert protection['kind'] == 'beginner' and protection['forfeited_us'] is None
        assert 71 * HOUR_US < protection['remaining_real_us'] <= 72 * HOUR_US
        assert ordinary.get(f'/api/v1/worlds/{wid}/diplomacy/relations').json() == []
        assert ordinary.get(f'/api/v1/worlds/{wid}/missions').json() == []
        assert admin_command(ordinary, f'/worlds/{wid}/advance',
            {'seconds': 1, 'reason': 'Forbidden ordinary player time control'}).status_code == 403
        # Intermediate source-only policy is not accidentally made selectable.
        assert admin_command(operator, '/worlds', {**body, 'ruleset': 'protection-1'}).status_code == 422
        assert admin_command(operator, '/worlds', {**body, 'ruleset': 'recovery-1'}).status_code == 422
        default = operator.post('/api/v1/admin/worlds', json={'name': 'Retained M5 default',
            'reason': 'Verify political preview preserves default'}, headers={'Idempotency-Key': str(uuid4())})
        assert default.status_code == 201, default.text
        with sessions() as db:
            assert db.get(World, wid).catalog_id == binding
            assert db.get(World, UUID(default.json()['world_id'])).catalog_id == DEFAULT
            assert all(db.get(World, identifier).catalog_id == binding for identifier, binding in retained.items())
            anchor = db.get(ProtectionAnchor, (wid, UUID(city['id'])))
            assert anchor.beginner_until_us - anchor.started_us == 72 * HOUR_US * speed
            assert db.scalar(select(func.count()).select_from(AdminAudit).where(
                AdminAudit.world_id == wid, AdminAudit.action == 'world_created')) == 1


@pytest.mark.parametrize('speed', [1, 5, 10])
@pytest.mark.parametrize('ruleset,binding', [('support-1', SUPPORT), ('alliance-1', ALLIANCE)])
def test_support_preview_requires_development_and_admin(speed, ruleset, binding):
    with player(admin=True) as operator, player() as ordinary:
        body = {'name': 'Support preview', 'mode': 'development', 'speed': speed,
                'ruleset': ruleset, 'reason': 'Verify restricted support preview'}
        assert admin_command(operator, '/worlds', {**body, 'mode': 'public'}).status_code == 422
        assert admin_command(ordinary, '/worlds', body).status_code == 403
        key = uuid4()
        created = admin_command(operator, '/worlds', body, key)
        assert created.status_code == 201, created.text
        assert admin_command(operator, '/worlds', body, key).json() == created.json()
        wid = UUID(created.json()['world_id'])
        join = {'city_name': 'Support city', 'faction': 'foundry'}
        assert command(ordinary, f'/{wid}/join', join).status_code == 404
        assert command(operator, f'/{wid}/join', join).status_code == 200
        city = operator.get(f'/api/v1/worlds/{wid}/city').json()
        assert city['alliance_available'] == (ruleset == 'alliance-1')
        assert city['escort_available'] and city['reinforcement_available']
        assert city['clock']['speed'] == speed
        with sessions() as db:
            world = db.get(World, wid)
            assert world.mode == 'development' and world.catalog_id == binding
            assert db.scalar(select(func.count()).select_from(AdminAudit).where(
                AdminAudit.world_id == wid, AdminAudit.action == 'world_created')) == 1


@pytest.mark.parametrize('ruleset,binding', [('alliance-1', ALLIANCE), ('support-1', SUPPORT), ('diplomacy-1', DIPLOMACY), ('city-combat-1', CITY_COMBAT),
                                          ('commander-capture-1', CAPTURE), ('interception-1', INTERCEPTION)])
def test_actual_cli_selects_diplomacy_for_fixed_speed_development_world(ruleset, binding):
    with player(admin=True) as operator:
        email = operator.get('/api/v1/auth/session').json()['email']
        result = subprocess.run([sys.executable, '-m', 'app.admin.bootstrap', 'create-world', '--actor', email,
            '--name', 'Explicit CLI diplomatic preview', '--ruleset', ruleset, '--speed', '10',
            '--mode', 'development', '--reason', 'Verify actual political operator selection'],
            capture_output=True, text=True, check=True)
        receipt = json.loads(result.stdout)
        assert receipt['clock']['speed'] == 10
        with sessions() as db:
            world = db.get(World, UUID(receipt['world_id']))
            assert world.mode == 'development' and world.catalog_id == binding
