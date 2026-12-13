"""Deterministic alliance roster transitions, independent of bilateral treaties.

The application must lock the world and check ownership, discovery, current
relations and world-wide membership before persisting a transition.
"""
from dataclasses import dataclass, replace
from typing import Literal
from uuid import UUID, uuid5

Role = Literal['leader', 'officer', 'member']
Action = Literal['invite', 'withdraw', 'accept', 'decline', 'promote', 'demote',
                 'transfer', 'remove', 'leave', 'disband']


@dataclass(frozen=True)
class Invitation:
    id: UUID
    issuer: UUID
    recipient: UUID


@dataclass(frozen=True)
class Roster:
    world_id: UUID
    alliance_id: UUID
    leader: UUID
    members: frozenset[UUID]
    officers: frozenset[UUID] = frozenset()
    invitations: tuple[Invitation, ...] = ()
    revision: int = 1
    capacity: int = 50
    disbanded: bool = False

    def __post_init__(self) -> None:
        if type(self.revision) is not int or self.revision < 1:
            raise ValueError('Invalid alliance revision')
        if type(self.capacity) is not int or self.capacity < 1 or len(self.members) > self.capacity:
            raise ValueError('Invalid alliance capacity')
        if self.disbanded:
            if self.members or self.officers or self.invitations:
                raise ValueError('Disbanded alliance retains rights')
            return
        if self.leader not in self.members or self.leader in self.officers or not self.officers <= self.members:
            raise ValueError('Invalid alliance roles')
        targets = {i.recipient for i in self.invitations}
        if (len(targets) != len(self.invitations) or targets & self.members or len(targets) > self.capacity
                or len({i.id for i in self.invitations}) != len(targets)
                or any(self.role(i.issuer) not in ('leader', 'officer') for i in self.invitations)):
            raise ValueError('Invalid alliance invitations')

    def role(self, city: UUID) -> Role | None:
        if city not in self.members:
            return None
        if city == self.leader:
            return 'leader'
        return 'officer' if city in self.officers else 'member'


def transition(roster: Roster, actor: UUID, action: Action, *, expected_revision: int,
               target: UUID | None = None, invitation_id: UUID | None = None) -> Roster:
    """IDs refer to cities. Invitation identity survives unrelated roster changes."""
    if roster.disbanded or type(expected_revision) is not int or expected_revision != roster.revision:
        raise ValueError('Inactive or stale alliance')
    revision = roster.revision + 1
    role = roster.role(actor)
    invitations = roster.invitations
    members = roster.members
    officers = roster.officers
    leader = roster.leader
    if action in ('accept', 'decline', 'withdraw'):
        pending = next((i for i in invitations if i.id == invitation_id), None)
        if pending is None or target is not None:
            raise ValueError('Missing exact invitation')
        if action == 'withdraw':
            if actor not in (leader, pending.issuer):
                raise ValueError('Cannot withdraw invitation')
        elif actor != pending.recipient:
            raise ValueError('Not the invited city')
        if action == 'accept':
            if len(members) >= roster.capacity:
                raise ValueError('Alliance full')
            members = members | {actor}
        invitations = tuple(i for i in invitations if i != pending)
    elif invitation_id is not None or role is None:
        raise ValueError('Invalid alliance command')
    elif action == 'invite':
        if role == 'member' or target is None or target in members:
            raise ValueError('Invalid alliance invite')
        if len(members) >= roster.capacity or len(invitations) >= roster.capacity:
            raise ValueError('Alliance capacity reached')
        if any(i.recipient == target for i in invitations):
            raise ValueError('Already invited')
        identifier = uuid5(roster.alliance_id, f'{roster.world_id}:{revision}:{actor}:{target}')
        invitations += (Invitation(identifier, actor, target),)
    elif action == 'leave':
        if target is not None or role == 'leader':
            raise ValueError('Transfer leadership or disband first')
        members = members - {actor}
        officers = officers - {actor}
    elif action == 'disband':
        if role != 'leader' or target is not None or len(members) != 1:
            raise ValueError('Only a sole leader may disband')
        return replace(roster, revision=revision, disbanded=True, members=frozenset(), invitations=())
    elif role != 'leader' or target is None or target == actor or target not in members:
        raise ValueError('Invalid roster management')
    elif action == 'promote' and target not in officers:
        officers = officers | {target}
    elif action == 'demote' and target in officers:
        officers = officers - {target}
    elif action == 'transfer':
        leader = target
        officers = officers - {target}
    elif action == 'remove':
        members = members - {target}
        officers = officers - {target}
    else:
        raise ValueError('Invalid role change')
    # Revocation of invitation authority also closes every outstanding offer
    # from that issuer. Reinstatement must never revive an earlier invitation.
    invitations = tuple(i for i in invitations if i.issuer == leader or i.issuer in officers)
    return replace(roster, leader=leader, members=members, officers=officers,
                   invitations=invitations, revision=revision)
