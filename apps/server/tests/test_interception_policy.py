"""Current physical facts, exact movement boundaries and fresh hostile legality."""
from dataclasses import FrozenInstanceError, replace
from uuid import uuid4

import pytest

from app.diplomacy.hostility import Party, Protection, protection_end
from app.diplomacy.interception import Transit, arrive, dispatch


def facts():
    world = uuid4()
    attacker = Party(world, uuid4(), uuid4(), Protection(10000))
    target = Transit(Party(world, uuid4(), uuid4(), Protection(0)), uuid4(), uuid4(), (7, 9), 100, 1000, 'outbound')
    return attacker, uuid4(), target


def test_current_alliance_blocks_interception_without_fabricating_a_bilateral_treaty():
    attacker, army, target = facts()
    attacker = replace(attacker, alliance_id=uuid4())
    target = replace(target, party=replace(target.party, alliance_id=uuid4()))
    launched = dispatch(attacker, army, target, 'neutral', 100, visible=True)
    assert launched.allowed
    member = replace(target, party=replace(target.party, alliance_id=attacker.alliance_id))
    denied = dispatch(attacker, army, member, 'neutral', 101, visible=True)
    assert not denied.allowed and denied.authorization.denial == 'alliance'
    assert denied.authorization.attacker_protection == attacker.protection
    assert denied.authorization.relation_after == 'neutral'
    hidden = dispatch(attacker, army, member, 'neutral', 101, visible=False)
    assert hidden.authorization.denial == 'not_visible'
    arriving = replace(attacker, protection=launched.authorization.attacker_protection)
    result = arrive(arriving, army, launched.anchor, member, target.position, 'neutral', 102, visible=True)
    assert not result.allowed and result.authorization.denial == 'alliance'
    assert result.authorization.attacker_protection.forfeited_us == 100
    assert arrive(arriving, army, launched.anchor, target, target.position, 'neutral', 102, visible=True).allowed


@pytest.mark.parametrize('status', ['outbound', 'returning'])
def test_actual_tile_window_is_half_open_and_dispatch_effects_require_presence(status):
    attacker, army, target = facts()
    target = replace(target, status=status)
    for at, expected in [(99, False), (100, True), (999, True), (1000, False), (1001, False)]:
        result = dispatch(attacker, army, target, 'trade_agreement', at, visible=True)
        assert result.allowed is expected
        if expected:
            assert result.anchor.position == (7, 9)
            assert result.authorization.relation_after == 'hostile'
            assert result.authorization.attacker_protection.forfeited_us == at
        else:
            assert result.miss == 'unavailable' and result.authorization is None and result.anchor is None
    assert attacker.protection.forfeited_us is None


@pytest.mark.parametrize('status,settled,due', [('completed', 100, 1000), ('outbound', 100, 100), ('returning', 100, 100)])
def test_completed_or_instantaneous_transit_does_not_create_a_hostile_order(status, settled, due):
    attacker, army, target = facts()
    result = dispatch(attacker, army, replace(target, status=status, settled_us=settled, due_us=due), 'war', 100, visible=True)
    assert not result.allowed and result.authorization is None


@pytest.mark.parametrize('relation,visible,denial', [('non_aggression', True, 'treaty'), ('allied', True, 'treaty'),
    ('neutral', False, 'not_visible')])
def test_dispatch_preserves_existing_treaty_visibility_and_protection_legality(relation, visible, denial):
    attacker, army, target = facts()
    result = dispatch(attacker, army, target, relation, 100, visible=visible)
    assert not result.allowed and result.anchor is None and result.authorization.denial == denial
    assert result.authorization.attacker_protection == attacker.protection


@pytest.mark.parametrize('speed', [1, 5, 10])
def test_exact_protection_end_and_new_recovery_are_rechecked_at_physical_arrival(speed):
    attacker, army, target = facts()
    end = protection_end(100, 24, speed)
    protected = replace(target, party=replace(target.party, protection=Protection(end)), due_us=end+100)
    assert not dispatch(attacker, army, protected, 'war', end-1, visible=True).allowed
    launched = dispatch(attacker, army, protected, 'war', end, visible=True)
    assert launched.allowed
    attacker = replace(attacker, protection=launched.authorization.attacker_protection)
    current = replace(protected, settled_us=end, party=replace(protected.party, protection=Protection(0, end+50)))
    rejected = arrive(attacker, army, launched.anchor, current, (7, 9), 'war', end+1, visible=True)
    assert not rejected.allowed and rejected.authorization.denial == 'recovery'
    assert rejected.authorization.attacker_protection == attacker.protection
    accepted = arrive(attacker, army, launched.anchor, current, (7, 9), 'war', end+50, visible=True)
    assert accepted.allowed and accepted.anchor == launched.anchor


@pytest.mark.parametrize('changed', ['world', 'city', 'account', 'army', 'mission'])
def test_target_identity_cannot_be_substituted_even_on_the_same_tile(changed):
    attacker, army, target = facts()
    anchor = dispatch(attacker, army, target, 'neutral', 100, visible=True).anchor
    if changed in {'world', 'city', 'account'}:
        target = replace(target, party=replace(target.party, **{changed+'_id': uuid4()}))
    else:
        target = replace(target, **{changed+'_id': uuid4()})
    result = arrive(attacker, army, anchor, target, (7, 9), 'neutral', 101, visible=True)
    assert not result.allowed and result.miss == 'identity_changed' and result.authorization is None


@pytest.mark.parametrize('changed', ['world', 'city', 'account', 'army'])
def test_interceptor_identity_cannot_borrow_another_accepted_order(changed):
    attacker, army, target = facts()
    anchor = dispatch(attacker, army, target, 'neutral', 100, visible=True).anchor
    if changed == 'army':
        army = uuid4()
    else:
        attacker = replace(attacker, **{changed+'_id': uuid4()})
    result = arrive(attacker, army, anchor, target, (7, 9), 'neutral', 101, visible=True)
    assert not result.allowed and result.miss == 'identity_changed'


@pytest.mark.parametrize('who', ['interceptor', 'target', 'both'])
def test_moved_target_never_homes_or_teleports_the_encounter(who):
    attacker, army, target = facts()
    anchor = dispatch(attacker, army, target, 'war', 100, visible=True).anchor
    if who != 'interceptor':
        target = replace(target, position=(8, 9))
    position = (8, 9) if who != 'target' else (7, 9)
    result = arrive(attacker, army, anchor, target, position, 'war', 101, visible=True)
    assert not result.allowed and result.miss == 'moved'


def test_arrival_requires_new_movement_state_and_fresh_treaty_or_sight():
    attacker, army, target = facts()
    launched = dispatch(attacker, army, target, 'neutral', 100, visible=True)
    assert not arrive(attacker, army, launched.anchor, target, (7, 9), 'neutral', 1000, visible=True).allowed
    # At the due boundary the authoritative worker may have moved the target
    # away, kept it waiting, or completed it; use that actual new state only.
    waiting = replace(target, settled_us=1000, due_us=1200, status='returning')
    assert arrive(attacker, army, launched.anchor, waiting, (7, 9), 'neutral', 1000, visible=True).allowed
    for relation, visible, denial in [('allied', True, 'treaty'), ('neutral', False, 'not_visible')]:
        result = arrive(attacker, army, launched.anchor, waiting, (7, 9), relation, 1000, visible=visible)
        assert not result.allowed and result.authorization.denial == denial
    with pytest.raises(FrozenInstanceError):
        launched.anchor.position = (8, 9)


def test_player_planned_ambush_can_meet_a_moving_target_without_reading_its_future_route():
    attacker, army, target = facts()
    launched = dispatch(attacker, army, target, 'war', 100, visible=True, meeting_point=(8, 9))
    assert launched.allowed and launched.anchor.position == (8, 9)
    # Choosing a tile ahead is not authority to damage a target still elsewhere.
    assert not arrive(attacker, army, launched.anchor, target, (8, 9), 'war', 150, visible=True).allowed
    entered = replace(target, position=(8, 9), settled_us=160, due_us=200)
    assert arrive(attacker, army, launched.anchor, entered, (8, 9), 'war', 160, visible=True).allowed
    assert not arrive(attacker, army, launched.anchor, entered, (8, 9), 'war', 200, visible=True).allowed
    departed = replace(entered, position=(9, 9), settled_us=200, due_us=250)
    assert not arrive(attacker, army, launched.anchor, departed, (8, 9), 'war', 200, visible=True).allowed


def test_native_owner_cross_world_self_and_backdated_arrival_guards():
    attacker, army, target = facts()
    for party, denial in [(replace(target.party, world_id=uuid4()), 'different_world'),
            (replace(target.party, account_id=attacker.account_id), 'self_target'),
            (replace(target.party, city_id=attacker.city_id), 'self_target')]:
        result = dispatch(attacker, army, replace(target, party=party), 'war', 100, visible=True)
        assert not result.allowed and result.authorization.denial == denial and result.anchor is None
    anchor = dispatch(attacker, army, target, 'war', 100, visible=True).anchor
    with pytest.raises(ValueError):
        arrive(attacker, army, anchor, target, (7, 9), 'war', 99, visible=True)
    for invalid in [True, -1, 1.5]:
        with pytest.raises(ValueError):
            replace(anchor, started_us=invalid)
    with pytest.raises(ValueError):
        replace(anchor, attacker_account_id='not-an-owned-id')


@pytest.mark.parametrize('fields', [{'settled_us': True}, {'due_us': False}, {'settled_us': -1}, {'due_us': 99},
    {'position': (True, 1)}, {'position': (-1, 1)}, {'position': (256, 1)}, {'position': [1, 2]},
    {'mission_id': 'not-an-owned-id'}, {'army_id': None}, {'status': 'paused'}])
def test_strict_native_fact_boundaries_reject_invalid_values(fields):
    _, _, target = facts()
    with pytest.raises(ValueError):
        replace(target, **fields)
