from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.cities.models import Ledger
from app.commanders import specials
from app.commanders.models import Commander
from app.content import Catalog, catalog_id, load_catalog
from app.database import sessions
from app.exploration.missions import Mission
from tests.test_city import command, player
from tests.test_commanders_api import acquire, listing
from tests.test_equipment_expeditions import expedition
from tests.test_expeditions import advance_to
from tests.test_m4_progression import advance


def test_special_content_identity_eligibility_and_immutable_prior_catalog():
    assert catalog_id(load_catalog('equipment-1')) == '5392bbb478a9db35a1ad51fd239ba6a1f0f0c36af3ac822e03b0c16f27fed6bf'
    assert not load_catalog('equipment-1').commanders.special_commanders
    rules = load_catalog('special-commanders-1').commanders
    world, owner = uuid4(), uuid4()
    options = specials.candidates(rules, world, owner)
    assert options == specials.candidates(rules, world, owner)
    assert {o.rarity for o in options} == {'legendary', 'mythic'}
    assert {o.identifier for o in options}.isdisjoint(o.identifier for o in specials.candidates(rules, uuid4(), owner))
    assert {o.identifier for o in options}.isdisjoint(o.identifier for o in specials.candidates(rules, world, uuid4()))
    for spec in rules.special_commanders.values():
        kinds = [str(i) for i in range(spec.expedition_kinds)]
        assert not specials.unlocked(spec, [], kinds)
        assert not specials.unlocked(spec, spec.technologies, [])
        assert specials.unlocked(spec, spec.technologies, kinds)
        if spec.expedition_kinds > 1:
            assert not specials.unlocked(spec, spec.technologies, ['raider_camp'] * 100)
    for changes in ({'technologies': ['missing']}, {'technologies': ['directorate_automation']},
                    {'expedition_kinds': 10}, {'attributes': {'warfare': 100}}):
        data = load_catalog('special-commanders-1').model_dump(exclude_unset=True)
        data['commanders']['special_commanders']['hearthwarden'].update(changes)
        with pytest.raises(ValidationError):
            Catalog.model_validate(data)


def research_hydroponics(operator, wid):
    for plot, building in [(1, 'command_center'), (3, 'research_institute')]:
        reply = command(operator, f'/{wid}/city/construction', {'plot': plot, 'building': building})
        assert reply.status_code == 200, reply.text
        advance(operator, wid, 1200)
    reply = command(operator, f'/{wid}/research', {'technology': 'hydroponics'})
    assert reply.status_code == 200, reply.text
    advance(operator, wid, 7200)
    assert 'hydroponics' in listing(operator, wid)['researched']


def test_actual_return_and_research_unlock_once_concurrent_paid_special_acquisition():
    with player(admin=True) as operator, player() as stranger:
        wid, cid, mid, home, _ = expedition(operator, ruleset='special-commanders-1')
        before = listing(operator, wid)
        assert before['returned_expedition_kinds'] == []
        special = next(c for c in before['special_candidates'] if c['call_sign'] == 'hearthwarden')
        assert not special['unlocked']
        assert acquire(operator, wid, special['id']).json()['detail'] == 'commander_special_locked'
        assert acquire(stranger, wid, special['id']).status_code == 404
        advance_to(wid, home)
        assert listing(operator, wid)['returned_expedition_kinds'] == ['raider_camp']
        assert acquire(operator, wid, special['id']).json()['detail'] == 'commander_special_locked'
        research_hydroponics(operator, wid)
        ready = listing(operator, wid)
        assert next(c for c in ready['special_candidates'] if c['id'] == special['id'])['unlocked']
        assert not next(c for c in ready['special_candidates'] if c['call_sign'] == 'white_signal')['unlocked']
        # Actual debit+insert rollback with no receipt or partial acquisition.
        with patch('app.commanders.service.notify', side_effect=RuntimeError('interrupted special hire')):
            with pytest.raises(RuntimeError, match='interrupted special hire'):
                acquire(operator, wid, special['id'])
        after = listing(operator, wid)
        assert not after['commanders'] and after['balances']['credits'] == ready['balances']['credits']
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: acquire(operator, wid, special['id']), range(2)))
        assert sorted(r.status_code for r in results) == [200, 409]
        after = listing(operator, wid)
        assert after['balances']['credits'] == ready['balances']['credits'] - special['credits_milli']
        assert after['commanders'][0]['rarity'] == 'legendary'
        assert after['commanders'][0]['attributes'] == special['attributes']
        assert next(c for c in after['special_candidates'] if c['id'] == special['id'])['recruited']
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Commander).where(Commander.city_id == cid)) == 1
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.city_id == cid,
                Ledger.reason == 'commander_recruitment')) == 1
        assert acquire(operator, wid, special['id']).json()['detail'] == 'commander_already_recruited'
        # Rotation changes do not offer another copy of the special commander.
        advance(operator, wid, 86400)
        assert next(c for c in listing(operator, wid)['special_candidates'] if c['id'] == special['id'])['recruited']


def test_unreturned_or_destroyed_victory_never_counts_for_special_unlock():
    with player(admin=True) as operator:
        wid, _, mid, home, _ = expedition(operator, ruleset='special-commanders-1')
        assert listing(operator, wid)['returned_expedition_kinds'] == []
        advance_to(wid, home)
        assert listing(operator, wid)['returned_expedition_kinds'] == ['raider_camp']
        # Explicit adversarial stored outcomes: read gates must not accept these.
        with sessions.begin() as db:
            db.get(Mission, mid).outcome = 'destroyed'
        assert listing(operator, wid)['returned_expedition_kinds'] == []
        with sessions.begin() as db:
            db.get(Mission, mid).outcome = 'recalled'
        assert listing(operator, wid)['returned_expedition_kinds'] == []

