"""Internal combined policy. Public creation remains gated."""
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.content import catalog_id, load_catalog
from app.database import sessions
from app.worlds.models import World
from app.worlds.schemas import CreateWorld
from tests.test_city import admin_command, player


def test_support_extends_only_interception_and_does_not_change_default():
    retained = load_catalog('interception-1')
    source = load_catalog('support-1')
    assert catalog_id(retained) == '90197a69882c2a7deb0bc5e488d7364e6d33cd4490ae688346547c974ac757db'
    assert catalog_id(source) == '51a14414d5d69421bf110ff14510f87a474c051ec1f757763b2bf7988626160c'
    data = source.model_dump(exclude_unset=True)
    assert data.pop('reinforcement') == dict(algorithm='reinforcement-1', maximum_active_grants=32,
        maximum_active_orders=16, maximum_station_seconds=3600)
    assert data.pop('escort') == dict(algorithm='escort-1', maximum_active_grants=16,
        maximum_active_orders=16, maximum_wait_seconds=3600, maximum_rendezvous_steps=16)
    assert data.pop('version') == 'support-1'
    assert data == retained.model_dump(exclude_unset=True, exclude={'version'})
    assert CreateWorld(name='Default city', reason='Verify retained default').ruleset == 'civic-progression-1'
    with pytest.raises(ValidationError) as error:
        CreateWorld(name='Internal world', reason='Verify creation gate', ruleset='support-1')
    assert [issue['loc'] for issue in error.value.errors()] == [('ruleset',)]


def test_alliance_preview_extends_only_support_and_requires_matching_policy(tmp_path, monkeypatch):
    support = load_catalog('support-1')
    source = load_catalog('alliance-1')
    data = source.model_dump(exclude_unset=True)
    assert data.pop('alliance') == {'algorithm': 'alliance-1', 'maximum_members': 50}
    assert data.pop('version') == 'alliance-1'
    assert data == support.model_dump(exclude_unset=True, exclude={'version'})
    override = tmp_path / 'catalog.json'
    monkeypatch.setenv('CATALOG_PATH', str(override))
    for catalog, target in [(support, source), (source, support)]:
        altered = catalog.model_copy(update={'version': target.version})
        override.write_text(altered.model_dump_json(exclude_unset=True), encoding='utf8')
        with pytest.raises(ValueError, match='Alliance policy'):
            load_catalog(target.version)


@pytest.mark.parametrize('variant', ['wrong_version', 'alliance', 'escort', 'reinforcement', 'missing', 'invalid'])
def test_catalog_override_cannot_enable_support_on_public_world(tmp_path, monkeypatch, variant):
    source = load_catalog('support-1')
    expected = load_catalog('interception-1')
    override = tmp_path / 'catalog.json'
    if variant == 'wrong_version':
        override.write_text(source.model_dump_json(exclude_unset=True))
    elif variant == 'alliance':
        altered = expected.model_copy(update={'alliance': load_catalog('alliance-1').alliance})
        override.write_text(altered.model_dump_json(exclude_unset=True))
    elif variant in {'escort', 'reinforcement'}:
        altered = expected.model_copy(update={variant: getattr(source, variant)})
        override.write_text(altered.model_dump_json(exclude_unset=True))
    elif variant == 'invalid':
        override.write_text('{')
    key = uuid4()
    body = {'name': f'Preview {key}', 'mode': 'public', 'ruleset': 'interception-1',
            'reason': 'Validate catalog binding before creating a world'}
    with player(admin=True) as operator:
        monkeypatch.setenv('CATALOG_PATH', str(override))
        rejected = admin_command(operator, '/worlds', body, key)
        assert rejected.status_code == 409 and rejected.json()['detail'] == 'catalog_unavailable'
        with sessions() as db:
            assert db.scalar(select(World.id).where(World.name == body['name'])) is None
        override.write_text(expected.model_dump_json(exclude_unset=True))
        created = admin_command(operator, '/worlds', body, key)
        assert created.status_code == 201, created.text
        assert created.json()['result']['world']['catalog_id'] == catalog_id(expected)
        override.write_text('{')
        assert admin_command(operator, '/worlds', body, key).json() == created.json()


def test_survival_activation_rejects_mismatched_override_without_rebinding(tmp_path, monkeypatch):
    with player(admin=True) as operator:
        created = admin_command(operator, '/worlds', {'name': 'Legacy development', 'mode': 'development',
            'ruleset': 'foundation-1', 'reason': 'Check explicit survival upgrade'})
        assert created.status_code == 201
        wid = UUID(created.json()['world_id'])
        override = tmp_path / 'catalog.json'
        override.write_text(load_catalog('support-1').model_dump_json(exclude_unset=True))
        monkeypatch.setenv('CATALOG_PATH', str(override))
        key = uuid4()
        path = f'/worlds/{wid}/survival'
        body = {'reason': 'Ensure only survival can be activated'}
        failed = admin_command(operator, path, body, key)
        assert failed.status_code == 409 and failed.json()['detail'] == 'catalog_unavailable'
        with sessions() as db:
            assert db.get(World, wid).catalog_id == created.json()['result']['world']['catalog_id']
        monkeypatch.delenv('CATALOG_PATH')
        result = admin_command(operator, path, body, key)
        assert result.status_code == 200, result.text
        assert result.json()['result']['catalog_id'] == catalog_id(load_catalog('survival-1'))
