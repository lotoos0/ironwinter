from uuid import uuid4

import pytest

from app.diplomacy.treaties import Pair, canonical, transition


def pair(relation='neutral'):
    return Pair(*canonical(uuid4(), uuid4()), relation)


@pytest.mark.parametrize('relation', ['neutral', 'non_aggression', 'trade_agreement', 'allied'])
def test_treaty_and_peace_need_other_party_acceptance(relation):
    initial = pair('war')
    identifier = uuid4()
    proposed = transition(initial, initial.first, 'propose', expected_revision=0,
        proposal_id=identifier, relation=relation)
    assert proposed.relation == 'war' and proposed.revision == 1
    with pytest.raises(ValueError):
        transition(proposed, initial.first, 'accept', expected_revision=1, proposal_id=identifier)
    accepted = transition(proposed, initial.second, 'accept', expected_revision=1, proposal_id=identifier)
    assert accepted.relation == relation and accepted.proposal is None and accepted.revision == 2
    assert initial.revision == 0 and initial.proposal is None


@pytest.mark.parametrize('action,proposer', [('reject', False), ('withdraw', True)])
def test_rejected_or_withdrawn_proposal_never_grants_rights(action, proposer):
    initial = pair()
    identifier = uuid4()
    state = transition(initial, initial.first, 'propose', expected_revision=0,
        proposal_id=identifier, relation='allied')
    actor = initial.first if proposer else initial.second
    result = transition(state, actor, action, expected_revision=1, proposal_id=identifier)
    assert result.relation == 'neutral' and result.proposal is None
    with pytest.raises(ValueError):
        transition(state, initial.second if proposer else initial.first, action,
            expected_revision=1, proposal_id=identifier)


def test_stale_replaced_and_foreign_commands_cannot_accept_or_overwrite_proposals():
    state = pair()
    identifier = uuid4()
    state = transition(state, state.first, 'propose', expected_revision=0,
        proposal_id=identifier, relation='non_aggression')
    for actor, revision, proposal in [(uuid4(), 1, identifier), (state.second, 0, identifier),
            (state.second, 1, uuid4())]:
        with pytest.raises(ValueError):
            transition(state, actor, 'accept', expected_revision=revision, proposal_id=proposal)
    with pytest.raises(ValueError):
        transition(state, state.second, 'propose', expected_revision=1, proposal_id=uuid4(), relation='allied')


@pytest.mark.parametrize('relation', ['allied', 'non_aggression'])
def test_blocking_treaty_must_end_before_war_and_invalidates_pending_proposal(relation):
    state = pair(relation)
    with pytest.raises(ValueError):
        transition(state, state.first, 'declare_war', expected_revision=0)
    proposal = uuid4()
    proposed = transition(state, state.second, 'propose', expected_revision=0,
        proposal_id=proposal, relation='trade_agreement')
    ended = transition(proposed, state.first, 'terminate', expected_revision=1)
    assert ended.relation == 'neutral' and ended.proposal is None
    war = transition(ended, state.first, 'declare_war', expected_revision=2)
    assert war.relation == 'war'
    with pytest.raises(ValueError):
        transition(war, state.first, 'terminate', expected_revision=3)
    with pytest.raises(ValueError):
        transition(ended, state.first, 'accept', expected_revision=2, proposal_id=proposal)


def test_self_noncanonical_and_invalid_terms_fail_closed():
    a, b = canonical(uuid4(), uuid4())
    with pytest.raises(ValueError):
        canonical(a, a)
    with pytest.raises(ValueError):
        Pair(b, a)
    with pytest.raises(ValueError):
        transition(Pair(a, b), a, 'propose', expected_revision=0, proposal_id=uuid4(), relation='war')
    with pytest.raises(ValueError):
        transition(Pair(a, b), a, 'declare_war', expected_revision=0, relation='allied')
