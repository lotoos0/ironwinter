"""Physical interception policy, independent of input, storage and wall clocks.

Application callers must prove native owned army/mission/catalog provenance and
current authorized vision, settle the shared world boundary first, and persist
accepted dispatch effects atomically. These facts alone never grant a battle,
cargo, escrow settlement, casualties or commander custody. No future target
route or client-supplied position may be used as authoritative state.
Arrival callers must prove an actual active interception mission at that point
and timestamp, or its provisioned, bounded patrol window, before invoking this
policy. A chosen ambush tile does not disclose or assume an enemy future route.
"""
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.diplomacy.hostility import Authorization, Party, Relation, authorize, timestamp
from app.exploration.geography import Point


def point(value: Point) -> None:
    if type(value) is not tuple or len(value) != 2 or any(type(c) is not int or not 0 <= c < 256 for c in value):
        raise ValueError('Invalid physical interception point')


def owner(party: Party) -> None:
    if not isinstance(party, Party) or any(not isinstance(value, UUID) for value in (
            party.world_id, party.city_id, party.account_id)):
        raise ValueError('Invalid interception owner')


@dataclass(frozen=True)
class Transit:
    party: Party
    mission_id: UUID
    army_id: UUID
    position: Point
    settled_us: int
    due_us: int
    status: Literal['outbound', 'returning', 'completed']

    def __post_init__(self) -> None:
        owner(self.party)
        if not isinstance(self.mission_id, UUID) or not isinstance(self.army_id, UUID):
            raise ValueError('Invalid interception target identity')
        point(self.position)
        timestamp(self.settled_us)
        timestamp(self.due_us)
        if self.due_us < self.settled_us or self.status not in {'outbound', 'returning', 'completed'}:
            raise ValueError('Invalid interception transit boundary')

    def present(self, at_us: int) -> bool:
        timestamp(at_us)
        # A due movement must settle before an encounter at the same timestamp.
        return self.status != 'completed' and self.settled_us <= at_us < self.due_us


@dataclass(frozen=True)
class Anchor:
    world_id: UUID
    attacker_city_id: UUID
    attacker_account_id: UUID
    attacker_army_id: UUID
    target_city_id: UUID
    target_account_id: UUID
    target_army_id: UUID
    target_mission_id: UUID
    position: Point
    started_us: int

    def __post_init__(self) -> None:
        if any(not isinstance(value, UUID) for value in (self.world_id, self.attacker_city_id,
                self.attacker_account_id, self.attacker_army_id, self.target_city_id,
                self.target_account_id, self.target_army_id, self.target_mission_id)):
            raise ValueError('Invalid interception anchor identity')
        point(self.position)
        timestamp(self.started_us)


@dataclass(frozen=True)
class Decision:
    authorization: Authorization | None
    anchor: Anchor | None = None
    miss: Literal['unavailable', 'identity_changed', 'moved'] | None = None

    @property
    def allowed(self) -> bool:
        return self.miss is None and self.authorization is not None and self.authorization.allowed


def dispatch(attacker: Party, army_id: UUID, target: Transit, relation: Relation,
             at_us: int, *, visible: bool, meeting_point: Point | None = None) -> Decision:
    owner(attacker)
    if not isinstance(army_id, UUID):
        raise ValueError('Invalid attacking army identity')
    position = target.position if meeting_point is None else meeting_point
    point(position)
    legal = authorize(attacker, target.party, relation, at_us, phase='dispatch', visible=visible)
    if not legal.allowed:
        return Decision(legal)
    if not target.present(at_us):
        # Do not expose a forfeiture effect for a physically rejected launch.
        return Decision(None, miss='unavailable')
    return Decision(legal, Anchor(attacker.world_id, attacker.city_id, attacker.account_id, army_id,
        target.party.city_id, target.party.account_id, target.army_id, target.mission_id, position, at_us))


def arrive(attacker: Party, army_id: UUID, anchor: Anchor, target: Transit, position: Point,
           relation: Relation, at_us: int, *, visible: bool) -> Decision:
    owner(attacker)
    timestamp(at_us)
    point(position)
    if not isinstance(army_id, UUID) or at_us < anchor.started_us:
        raise ValueError('Invalid interception arrival')
    if ((attacker.world_id, attacker.city_id, attacker.account_id, army_id) !=
            (anchor.world_id, anchor.attacker_city_id, anchor.attacker_account_id, anchor.attacker_army_id)
            or (target.party.world_id, target.party.city_id, target.party.account_id, target.army_id, target.mission_id) !=
            (anchor.world_id, anchor.target_city_id, anchor.target_account_id, anchor.target_army_id, anchor.target_mission_id)):
        return Decision(None, miss='identity_changed')
    legal = authorize(attacker, target.party, relation, at_us, phase='arrival', visible=visible)
    if not legal.allowed:
        return Decision(legal)
    if not target.present(at_us):
        return Decision(None, miss='unavailable')
    if position != anchor.position or target.position != anchor.position:
        return Decision(None, miss='moved')
    return Decision(legal, anchor)
