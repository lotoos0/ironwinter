"""Escort policy only: no native launch, movement, battle or escrow claim."""
from dataclasses import replace
from uuid import uuid4

import pytest

from app.diplomacy.escorts import Consent, Decision, arrive, dispatch
from app.diplomacy.hostility import Party, Protection
from app.diplomacy.interception import Transit


def scenario():
    world = uuid4()
    owner = Party(world, uuid4(), uuid4(), Protection(1000))
    provider = Party(world, uuid4(), uuid4(), Protection(1000))
    convoy = Transit(owner, uuid4(), uuid4(), (5, 5), 10, 30, 'outbound')
    escort = Transit(provider, uuid4(), uuid4(), (3, 3), 10, 30, 'outbound')
    consent = Consent(uuid4(), world, convoy.mission_id, owner.city_id, owner.account_id,
        provider.city_id, provider.account_id, 0, 1, True)
    result = dispatch(provider, escort.army_id, escort.mission_id, convoy, consent, 'neutral', 10)
    assert result.allowed and result.anchor is not None
    return convoy, escort, consent, result.anchor


def test_missing_acceptance_anchor_is_not_an_authorization():
    assert not Decision(None).allowed


def test_friendly_acceptance_does_not_move_convoy_or_forfeit_protection_or_disclose_route():
    convoy, escort, consent, anchor = scenario()
    assert convoy.position == (5, 5) and escort.position == (3, 3)
    assert convoy.party.protection.active(10) == escort.party.protection.active(10) == 'beginner'
    assert not arrive(anchor, escort, convoy, consent, 'allied', 10).allowed
    escort = replace(escort, position=(5, 5))
    assert arrive(anchor, escort, convoy, consent, 'neutral', 10).allowed
    # Both parties can travel normally; accepted identity, not a homing point,
    # decides a later real co-location. No path is part of the authority fact.
    moved = replace(convoy, position=(6, 5), settled_us=20, due_us=40)
    assert arrive(anchor, escort, moved, consent, 'neutral', 20).denial == 'not_colocated'
    assert arrive(anchor, replace(escort, position=(6, 5), settled_us=20, due_us=40),
        moved, consent, 'neutral', 20).allowed


@pytest.mark.parametrize('relation', ['neutral', 'non_aggression', 'trade_agreement', 'allied'])
def test_other_friendly_rights_never_replace_exact_convoy_owner_consent(relation):
    convoy, escort, _, _ = scenario()
    assert dispatch(escort.party, escort.army_id, escort.mission_id, convoy, None, relation, 10).denial == 'consent_required'


@pytest.mark.parametrize('field', ['world_id', 'convoy_mission_id', 'convoy_city_id', 'convoy_account_id',
    'provider_city_id', 'provider_account_id'])
def test_mismatched_consent_scope_cannot_authorize_another_convoy_or_provider(field):
    convoy, escort, consent, _ = scenario()
    # Change paired identity fields together when necessary to construct a
    # structurally valid but wrong grant, rather than bypass its validation.
    wrong = replace(consent, **{field: uuid4()})
    assert dispatch(escort.party, escort.army_id, escort.mission_id, convoy, wrong, 'neutral', 10).denial == 'consent_required'


@pytest.mark.parametrize('relation', ['hostile', 'war'])
def test_new_hostility_blocks_friendly_attachment_without_forging_any_attack(relation):
    convoy, escort, consent, anchor = scenario()
    assert arrive(anchor, replace(escort, position=convoy.position), convoy, consent, relation, 10).denial == 'hostile_relation'


def test_revoke_regrant_requires_new_accepted_order_not_a_reused_coupon():
    convoy, escort, consent, anchor = scenario()
    escort = replace(escort, position=convoy.position)
    assert arrive(anchor, escort, convoy, replace(consent, allowed=False), 'neutral', 10).denial == 'consent_required'
    granted = replace(consent, id=uuid4(), revision=3)
    assert arrive(anchor, escort, convoy, granted, 'neutral', 10).denial == 'consent_changed'
    assert arrive(anchor, escort, convoy, replace(consent, issued_us=11), 'neutral', 10).denial == 'consent_required'


@pytest.mark.parametrize('which', ['convoy', 'escort'])
@pytest.mark.parametrize('field', ['mission_id', 'army_id', 'party'])
def test_accepted_participant_substitution_fails_before_physical_admission(which, field):
    convoy, escort, consent, anchor = scenario()
    value = Party(uuid4(), uuid4(), uuid4(), Protection(0)) if field == 'party' else uuid4()
    if which == 'convoy':
        convoy = replace(convoy, **{field: value})
    else:
        escort = replace(escort, **{field: value})
    assert arrive(anchor, escort, convoy, consent, 'neutral', 10).denial == 'identity_changed'


@pytest.mark.parametrize('which', ['convoy', 'escort'])
@pytest.mark.parametrize('at', [9, 30, 31])
def test_presence_is_half_open_and_due_movements_must_settle_first(which, at):
    convoy, escort, consent, anchor = scenario()
    escort = replace(escort, position=convoy.position)
    if at < anchor.started_us:
        with pytest.raises(ValueError):
            arrive(anchor, escort, convoy, consent, 'neutral', at)
    else:
        if which == 'escort':
            convoy = replace(convoy, due_us=40)
        else:
            escort = replace(escort, due_us=40)
        assert arrive(anchor, escort, convoy, consent, 'neutral', at).denial == 'unavailable'


def test_completed_targets_self_transport_and_cross_world_cannot_be_accepted():
    convoy, escort, consent, _ = scenario()
    assert dispatch(escort.party, escort.army_id, escort.mission_id,
        replace(convoy, status='completed'), consent, 'neutral', 10).denial == 'unavailable'
    assert dispatch(escort.party, convoy.army_id, escort.mission_id, convoy, consent, 'neutral', 10).denial == 'self_transport'
    assert dispatch(replace(escort.party, world_id=uuid4()), escort.army_id, escort.mission_id,
        convoy, consent, 'neutral', 10).denial == 'different_world'


def test_separately_owned_armies_of_same_city_can_use_explicit_matching_consent():
    convoy, escort, consent, _ = scenario()
    escort = replace(escort, party=convoy.party, position=convoy.position)
    consent = replace(consent, provider_city_id=convoy.party.city_id, provider_account_id=convoy.party.account_id)
    accepted = dispatch(escort.party, escort.army_id, escort.mission_id, convoy, consent, 'neutral', 10)
    assert accepted.anchor and arrive(accepted.anchor, escort, convoy, consent, 'neutral', 10).allowed


@pytest.mark.parametrize('change', [{'allowed':1}, {'issued_us':True}, {'revision':-1}, {'id':'not-a-uuid'}])
def test_untyped_or_invalid_consent_facts_are_rejected(change):
    _, _, consent, _ = scenario()
    with pytest.raises(ValueError):
        replace(consent, **change)
