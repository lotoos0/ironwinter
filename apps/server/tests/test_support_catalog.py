"""Internal combined policy. Public creation remains gated."""
import pytest
from pydantic import ValidationError

from app.content import catalog_id, load_catalog
from app.worlds.schemas import CreateWorld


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
