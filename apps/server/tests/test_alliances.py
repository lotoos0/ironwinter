from dataclasses import replace
from uuid import UUID

import pytest

from app.diplomacy.alliances import Roster, transition

leader, officer, guest, other, stranger = (UUID(int=n) for n in range(1, 6))
initial = Roster(UUID(int=100), UUID(int=200), leader, frozenset({leader}))


def act(state, actor, action, **kwargs):
    return transition(state, actor, action, expected_revision=state.revision, **kwargs)


def recruit(state, city):
    pending = act(state, leader, 'invite', target=city)
    return act(pending, city, 'accept', invitation_id=pending.invitations[-1].id)


def test_invitation_identity_is_deterministic_scoped_and_single_use():
    pending = act(initial, leader, 'invite', target=guest)
    assert initial.invitations == () and pending.role(guest) is None
    assert pending == act(initial, leader, 'invite', target=guest)
    key = pending.invitations[0].id
    for different in [replace(initial, world_id=other), replace(initial, alliance_id=other)]:
        assert act(different, leader, 'invite', target=guest).invitations[0].id != key
    for actor, action in [(leader, 'accept'), (stranger, 'decline'), (guest, 'withdraw')]:
        with pytest.raises(ValueError):
            act(pending, actor, action, invitation_id=key)
    with pytest.raises(ValueError):
        act(pending, leader, 'invite', target=guest)
    declined = act(pending, guest, 'decline', invitation_id=key)
    renewed = act(declined, leader, 'invite', target=guest)
    with pytest.raises(ValueError):
        act(renewed, guest, 'accept', invitation_id=key)
    assert not act(renewed, leader, 'withdraw', invitation_id=renewed.invitations[0].id).invitations


@pytest.mark.parametrize('action', ['demote', 'remove', 'leave'])
def test_revoking_officer_authority_closes_only_their_pending_offers(action):
    state = recruit(initial, officer)
    with pytest.raises(ValueError):
        act(state, officer, 'invite', target=guest)
    state = act(state, leader, 'promote', target=officer)
    state = act(state, officer, 'invite', target=guest)
    state = act(state, leader, 'invite', target=other)
    first, second = state.invitations
    with pytest.raises(ValueError):
        act(state, officer, 'withdraw', invitation_id=second.id)
    state = act(state, officer, 'leave') if action == 'leave' else act(state, leader, action, target=officer)
    assert state.invitations == (second,)
    assert state.role(officer) == ('member' if action == 'demote' else None)
    with pytest.raises(ValueError):
        act(state, guest, 'accept', invitation_id=first.id)
    assert act(state, other, 'accept', invitation_id=second.id).role(other) == 'member'


def test_leadership_transfer_and_terminal_disband():
    state = recruit(initial, officer)
    state = act(state, leader, 'promote', target=officer)
    state = act(state, leader, 'invite', target=guest)
    for actor, action, target in [(leader, 'leave', None), (leader, 'disband', None),
                                  (officer, 'remove', leader), (officer, 'transfer', officer),
                                  (leader, 'demote', leader), (leader, 'transfer', stranger)]:
        with pytest.raises(ValueError):
            act(state, actor, action, target=target)
    state = act(state, leader, 'transfer', target=officer)
    assert state.role(officer) == 'leader' and state.role(leader) == 'member'
    assert not state.officers and not state.invitations
    state = act(state, leader, 'leave')
    state = act(state, officer, 'invite', target=guest)
    closed = act(state, officer, 'disband')
    assert closed.disbanded and not closed.invitations and closed.role(officer) is None
    with pytest.raises(ValueError):
        act(closed, officer, 'invite', target=guest)


def test_last_slot_requires_fresh_revision_and_available_capacity():
    state = initial
    for i in range(300, 348):
        state = recruit(state, UUID(int=i))
    state = act(state, leader, 'invite', target=guest)
    state = act(state, leader, 'invite', target=other)
    first, second = state.invitations
    full = act(state, guest, 'accept', invitation_id=first.id)
    assert len(full.members) == 50
    with pytest.raises(ValueError, match='stale'):
        transition(full, other, 'accept', expected_revision=state.revision, invitation_id=second.id)
    with pytest.raises(ValueError, match='full'):
        act(full, other, 'accept', invitation_id=second.id)
    freed = act(full, guest, 'leave')
    assert act(freed, other, 'accept', invitation_id=second.id).role(other) == 'member'
