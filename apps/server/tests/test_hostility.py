"""Boundary-time protection and treaty changes, without enabling public PvP."""
from dataclasses import replace
from uuid import uuid4

import pytest

from app.diplomacy.hostility import HOUR_US, Party, Protection, authorize, protection_end


def parties():
    world = uuid4()
    return (Party(world, uuid4(), uuid4(), Protection(72*HOUR_US)),
        Party(world, uuid4(), uuid4(), Protection(0)))


@pytest.mark.parametrize('speed', [1, 5, 10])
def test_real_hour_protection_has_exact_exclusive_end_at_every_fixed_speed(speed):
    start = 1952
    end = protection_end(start, 72, speed)
    assert end-start == 72*3600*1_000_000*speed
    state = Protection(end)
    assert state.active(end-1) == 'beginner'
    assert state.active(end) is None
    assert state.active(end+1) is None
    recovery = state.recover(end, 24, speed)
    assert recovery.active(end) == 'recovery'
    assert recovery.active(end+24*HOUR_US*speed) is None


def test_accepted_hostility_forfeits_both_protections_and_records_consequence_once():
    attacker, defender = parties()
    attacker = replace(attacker, protection=Protection(72*HOUR_US, 100*HOUR_US))
    result = authorize(attacker, defender, 'trade_agreement', 100, phase='dispatch', visible=True)
    assert result.allowed and result.relation_after == 'hostile'
    assert result.attacker_protection.active(99) == 'beginner'
    assert result.attacker_protection.active(100) is None
    assert result.attacker_protection.forfeit(101).forfeited_us == 100
    assert attacker.protection.forfeited_us is None  # immutable input
    renewed = result.attacker_protection.recover(200, 24, 1)
    assert renewed.beginner_until_us == 0
    assert renewed.recovery_until_us == 200+24*HOUR_US
    assert renewed.active(200) == 'recovery'
    assert renewed.active(renewed.recovery_until_us) is None


@pytest.mark.parametrize('relation', ['neutral', 'hostile', 'war', 'trade_agreement'])
def test_defender_protection_cannot_be_bypassed_by_war_or_protected_attacker(relation):
    attacker, defender = parties()
    defender = replace(defender, protection=Protection(500, 1000))
    for now, expected in [(499, 'beginner'), (500, 'recovery'), (999, 'recovery')]:
        result = authorize(attacker, defender, relation, now, phase='dispatch', visible=True)
        assert not result.allowed and result.denial == expected
        assert result.attacker_protection == attacker.protection
        assert result.relation_after == relation
    result = authorize(attacker, defender, relation, 1000, phase='dispatch', visible=True)
    assert result.allowed and result.relation_after == ('war' if relation == 'war' else 'hostile')


@pytest.mark.parametrize('relation', ['non_aggression', 'allied'])
def test_treaty_blocks_initiation_without_losing_protection(relation):
    attacker, defender = parties()
    result = authorize(attacker, defender, relation, 100, phase='dispatch', visible=True)
    assert result.denial == 'treaty' and result.relation_after == relation
    assert result.attacker_protection == attacker.protection


def test_arrival_rechecks_new_recovery_treaty_and_visibility_without_undoing_launch():
    attacker, defender = parties()
    launch = authorize(attacker, defender, 'neutral', 100, phase='dispatch', visible=True)
    attacker = replace(attacker, protection=launch.attacker_protection)
    recovered = replace(defender, protection=defender.protection.recover(150, 24, 1))
    for target, relation, visible, denial in [(recovered, 'hostile', True, 'recovery'),
            (defender, 'non_aggression', True, 'treaty'), (defender, 'hostile', False, 'not_visible')]:
        arrival = authorize(attacker, target, relation, 200, phase='arrival', visible=visible)
        assert arrival.denial == denial and arrival.relation_after == relation
        assert arrival.attacker_protection.forfeited_us == 100
    assert authorize(attacker, defender, 'hostile', 200, phase='arrival', visible=True).allowed


def test_world_owner_and_visibility_gates_precede_private_protection_details():
    attacker, defender = parties()
    protected = replace(defender, protection=Protection(1000))
    for target, visible, denial in [(replace(protected, world_id=uuid4()), True, 'different_world'),
            (replace(protected, account_id=attacker.account_id), True, 'self_target'),
            (replace(protected, city_id=attacker.city_id), True, 'self_target'),
            (protected, False, 'not_visible')]:
        result = authorize(attacker, target, 'neutral', 100, phase='dispatch', visible=visible)
        assert result.denial == denial and result.attacker_protection == attacker.protection


def test_duplicate_recovery_never_shortens_existing_window_or_restores_forfeited_beginner():
    state = Protection(0).recover(100, 24, 1)
    assert state.recover(100, 24, 1) == state
    assert state.recover(101, 1, 1).recovery_until_us == state.recovery_until_us
    with pytest.raises(ValueError):
        state.forfeit(200).recover(199, 24, 1)


@pytest.mark.parametrize('at', [-1, True, 1.5])
def test_invalid_timestamps_fail_before_authorization(at):
    attacker, defender = parties()
    with pytest.raises(ValueError):
        authorize(attacker, defender, 'neutral', at, phase='dispatch', visible=True)


@pytest.mark.parametrize('hours,speed', [(0, 1), (721, 1), (True, 1), (24, True), (24, 2)])
def test_invalid_clock_or_duration_is_rejected(hours, speed):
    with pytest.raises(ValueError):
        protection_end(0, hours, speed)


def test_unknown_relations_and_non_boolean_visibility_are_rejected():
    attacker, defender = parties()
    with pytest.raises(ValueError):
        authorize(attacker, defender, 'friend', 100, phase='dispatch', visible=True)
    with pytest.raises(ValueError):
        authorize(attacker, defender, 'neutral', 100, phase='retry', visible=True)
    with pytest.raises(ValueError):
        authorize(attacker, defender, 'neutral', 100, phase='dispatch', visible=1)
