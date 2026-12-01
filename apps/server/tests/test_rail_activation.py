"""Explicit audited rail preview creation; accepted M5 default remains unchanged."""
import json
import subprocess
import sys
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.admin.models import AdminAudit
from app.database import sessions
from app.worlds.models import World
from tests.test_city import admin_command, command, player

RAIL = '8903e1f69d6113008ed4ce37679b9b0ed5939007946191e7c3930b1c461a6b98'
DEFAULT = '9918fb2752e4b0f5bbb761c330a4555cb20a6bfa7db2d3931da3c2494da4f9dc'


def test_explicit_rail_api_preview_is_audited_idempotent_joinable_and_preserves_default_and_roles():
    with player(admin=True) as operator, player() as ordinary:
        body = {'name': 'Explicit rail preview', 'mode': 'public', 'speed': 5,
            'ruleset': 'rail-1', 'reason': 'Verify authored rail preview activation'}
        assert admin_command(ordinary, '/worlds', body).status_code == 403
        key = uuid4()
        created = admin_command(operator, '/worlds', body, key)
        assert created.status_code == 201, created.text
        assert admin_command(operator, '/worlds', body, key).json() == created.json()
        wid = UUID(created.json()['world_id'])
        assert command(ordinary, f'/{wid}/join', {'city_name': 'Ordinary Rail City', 'faction': 'iron_rail'}).status_code == 200
        city = ordinary.get(f'/api/v1/worlds/{wid}/city').json()
        assert city['rail_available'] and city['market_available'] and city['clock']['speed'] == 5
        overview = ordinary.get(f'/api/v1/worlds/{wid}/rail').json()
        assert overview['rules']['facility'] == 'railway_station' and overview['rules']['maximum_order_edges'] == 32
        assert admin_command(ordinary, f'/worlds/{wid}/advance', {'seconds': 1, 'reason': 'Forbidden player time control'}).status_code == 403
        default = operator.post('/api/v1/admin/worlds', json={'name': 'Accepted M5 default retained',
            'reason': 'Verify rail preview does not change default'}, headers={'Idempotency-Key': str(uuid4())})
        assert default.status_code == 201, default.text
        with sessions() as db:
            assert db.get(World, wid).catalog_id == RAIL
            assert db.get(World, UUID(default.json()['world_id'])).catalog_id == DEFAULT
            assert db.scalar(select(func.count()).select_from(AdminAudit).where(AdminAudit.world_id == wid,
                AdminAudit.action == 'world_created')) == 1


def test_local_operator_cli_can_explicitly_create_rail_preview_with_fixed_speed():
    with player(admin=True) as operator:
        email = operator.get('/api/v1/auth/session').json()['email']
        result = subprocess.run([sys.executable, '-m', 'app.admin.bootstrap', 'create-world', '--actor', email,
            '--name', 'Explicit CLI rail preview', '--ruleset', 'rail-1', '--speed', '10', '--mode', 'development',
            '--reason', 'Verify actual local operator rail preview creation'], capture_output=True, text=True, check=True)
        receipt = json.loads(result.stdout)
        wid = UUID(receipt['world_id'])
        assert receipt['clock']['speed'] == 10
        with sessions() as db:
            assert db.get(World, wid).catalog_id == RAIL
            assert db.get(World, wid).mode == 'development'
