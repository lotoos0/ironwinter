"""Explicit audited courier preview, unchanged old worlds/default and fixed operator clocks."""
import json
import subprocess
import sys
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.admin.models import AdminAudit
from app.content import catalog_id, load_catalog
from app.database import sessions
from app.worlds.models import World
from tests.test_city import admin_command, command, player

SUPPLY = 'f1976cde60dcb8bcffcaaebe7e8fe4438c8b7c07a6a534550df16c20929da76e'
DEFAULT = '9918fb2752e4b0f5bbb761c330a4555cb20a6bfa7db2d3931da3c2494da4f9dc'
FRIENDLY = 'aabe97fbff0c50755bd237e5a82b1c7d4a61c5d204e40d971ae7b41cb14ee666'


@pytest.mark.parametrize('ruleset,expected', [('field-supply-1', SUPPLY), ('friendly-supply-1', FRIENDLY)])
def test_explicit_courier_preview_is_audited_joinable_idempotent_and_preserves_every_retained_binding(ruleset, expected):
    assert catalog_id(load_catalog(ruleset)) == expected
    with sessions() as db:
        retained = dict(db.execute(select(World.id, World.catalog_id)).all())
    with player(admin=True) as operator, player() as ordinary:
        body = {'name': 'Explicit field-supply preview', 'mode': 'public', 'speed': 5,
            'ruleset': ruleset, 'reason': 'Verify real courier preview activation'}
        assert admin_command(ordinary, '/worlds', body).status_code == 403
        key = uuid4()
        created = admin_command(operator, '/worlds', body, key)
        assert created.status_code == 201, created.text
        assert admin_command(operator, '/worlds', body, key).json() == created.json()
        wid = UUID(created.json()['world_id'])
        joined = command(ordinary, f'/{wid}/join', {'city_name': 'Ordinary Supply City', 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
        city = ordinary.get(f'/api/v1/worlds/{wid}/city').json()
        assert city['field_supply_available'] and city['rail_available'] and city['clock']['speed'] == 5
        assert city['field_supply_rules'] == load_catalog(ruleset).field_supply.model_dump()
        assert not ordinary.get(f'/api/v1/worlds/{wid}/missions').json()
        assert admin_command(ordinary, f'/worlds/{wid}/advance',
            {'seconds': 1, 'reason': 'Forbidden ordinary player time control'}).status_code == 403
        default = operator.post('/api/v1/admin/worlds', json={'name': 'M5 default still retained',
            'reason': 'Verify courier preview keeps accepted default'}, headers={'Idempotency-Key': str(uuid4())})
        assert default.status_code == 201, default.text
        with sessions() as db:
            assert db.get(World, wid).catalog_id == expected
            assert db.get(World, UUID(default.json()['world_id'])).catalog_id == DEFAULT
            assert all(db.get(World, identifier).catalog_id == binding for identifier, binding in retained.items())
            assert db.scalar(select(func.count()).select_from(AdminAudit).where(
                AdminAudit.world_id == wid, AdminAudit.action == 'world_created')) == 1


@pytest.mark.parametrize('ruleset,expected', [('field-supply-1', SUPPLY), ('friendly-supply-1', FRIENDLY)])
def test_actual_local_operator_cli_can_select_fixed_x10_courier_preview(ruleset, expected):
    with player(admin=True) as operator:
        email = operator.get('/api/v1/auth/session').json()['email']
        result = subprocess.run([sys.executable, '-m', 'app.admin.bootstrap', 'create-world', '--actor', email,
            '--name', 'Explicit CLI courier preview', '--ruleset', ruleset, '--speed', '10',
            '--mode', 'development', '--reason', 'Verify actual local courier operator selection'],
            capture_output=True, text=True, check=True)
        receipt = json.loads(result.stdout)
        assert receipt['clock']['speed'] == 10
        with sessions() as db:
            world = db.get(World, UUID(receipt['world_id']))
            assert world.mode == 'development' and world.catalog_id == expected
