"""Pure bilateral consent: proposals never grant a treaty before acceptance."""
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.diplomacy.hostility import RELATIONS, Relation

Treaty = Literal['neutral', 'non_aggression', 'trade_agreement', 'allied']
Action = Literal['propose', 'accept', 'reject', 'withdraw', 'terminate', 'declare_war']
TREATIES = {'neutral', 'non_aggression', 'trade_agreement', 'allied'}


@dataclass(frozen=True)
class Proposal:
    id: UUID
    proposer: UUID
    relation: Treaty
    base_revision: int


@dataclass(frozen=True)
class Pair:
    first: UUID
    second: UUID
    relation: Relation = 'neutral'
    revision: int = 0
    proposal: Proposal | None = None

    def __post_init__(self) -> None:
        if self.first.int >= self.second.int or self.relation not in RELATIONS:
            raise ValueError('Invalid canonical diplomatic pair')
        if type(self.revision) is not int or self.revision < 0:
            raise ValueError('Invalid relation revision')
        if self.proposal is not None and (self.proposal.proposer not in {self.first, self.second}
                or self.proposal.relation not in TREATIES or self.proposal.base_revision != self.revision):
            raise ValueError('Invalid current treaty proposal')


def canonical(a: UUID, b: UUID) -> tuple[UUID, UUID]:
    if a == b:
        raise ValueError('Self diplomacy is invalid')
    return (a, b) if a.int < b.int else (b, a)


def transition(pair: Pair, actor: UUID, action: Action, *, expected_revision: int,
               proposal_id: UUID | None = None, relation: Treaty | None = None) -> Pair:
    """The application authorizes world/city ownership and persists once-only events.

    This function never forfeits protection or authorizes combat. War declarations
    must apply their protection consequences in that same future transaction.
    """
    if actor not in {pair.first, pair.second}:
        raise ValueError('Not a diplomatic party')
    if type(expected_revision) is not int or expected_revision != pair.revision:
        raise ValueError('Stale diplomatic revision')
    pending = pair.proposal
    if action == 'propose':
        if proposal_id is None or relation not in TREATIES or relation == pair.relation:
            raise ValueError('Invalid treaty proposal')
        if pending is not None:
            raise ValueError('Resolve the existing proposal first')
        assert relation is not None
        return Pair(pair.first, pair.second, pair.relation, pair.revision+1,
            Proposal(proposal_id, actor, relation, pair.revision+1))
    if relation is not None:
        raise ValueError('Unexpected treaty terms')
    if action in {'accept', 'reject', 'withdraw'}:
        if pending is None or proposal_id != pending.id:
            raise ValueError('Missing current proposal')
        if (action == 'withdraw') != (actor == pending.proposer):
            raise ValueError('Wrong proposal party')
        return Pair(pair.first, pair.second, pending.relation if action == 'accept' else pair.relation,
            pair.revision+1)
    if proposal_id is not None:
        raise ValueError('Unexpected proposal identity')
    if action == 'terminate':
        if pair.relation not in {'non_aggression', 'trade_agreement', 'allied'}:
            raise ValueError('Peace requires bilateral consent')
        return Pair(pair.first, pair.second, 'neutral', pair.revision+1)
    if action == 'declare_war':
        if pair.relation in {'non_aggression', 'allied', 'war'}:
            raise ValueError('Terminate blocking treaty before war')
        return Pair(pair.first, pair.second, 'war', pair.revision+1)
    raise ValueError('Unknown diplomatic action')
