"""Explicit new-world source selection preserves immutable retained catalogs."""
from app.content import catalog_id, load_catalog
from app.worlds.schemas import CreateWorld


def test_interception_source_only_adds_versioned_policy_to_retained_capture_catalog():
    retained = load_catalog('commander-capture-1')
    source = load_catalog('interception-1')
    assert catalog_id(retained) == '7dd753d01685a4429b9378dfa1119816d374397fc80b2e8b960455f520efad3e'
    old, new = retained.model_dump(exclude_unset=True), source.model_dump(exclude_unset=True)
    old.pop('version')
    assert new.pop('version') == 'interception-1'
    assert new.pop('interception') == {'algorithm': 'interception-1',
        'maximum_active_orders': 16, 'maximum_patrol_seconds': 3600}
    assert old == new
    assert catalog_id(source) == '90197a69882c2a7deb0bc5e488d7364e6d33cd4490ae688346547c974ac757db'
    assert load_catalog('civic-progression-1').interception is None
    assert retained.interception is None


def test_explicit_interception_selection_preserves_the_world_creation_default():
    assert CreateWorld(name='Retained default', reason='Verify retained default').ruleset == 'civic-progression-1'
    assert CreateWorld(name='Explicit interception', reason='Verify explicit preview',
        ruleset='interception-1').ruleset == 'interception-1'
