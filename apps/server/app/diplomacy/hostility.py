"""Pure dispatch/arrival legality; callers persist accepted effects transactionally.

No clock reads, DB access or client permission flags belong in this module.
World speed is fixed; real-hour protection is represented in simulation time.
This kernel does not activate player attacks or replace NPC raid rules.
"""
from dataclasses import dataclass, replace
from typing import Literal
from uuid import UUID

Relation = Literal['neutral', 'hostile', 'war', 'non_aggression', 'trade_agreement', 'allied']
Phase = Literal['dispatch', 'arrival']
Denial = Literal['different_world', 'self_target', 'not_visible', 'treaty', 'alliance', 'beginner', 'recovery']
HOUR_US = 3_600_000_000
RELATIONS = {'neutral', 'hostile', 'war', 'non_aggression', 'trade_agreement', 'allied'}


def timestamp(value: int) -> None:
    if type(value) is not int or value < 0:
        raise ValueError('Expected a nonnegative simulation timestamp')


def protection_end(start_us: int, real_hours: int, speed: int) -> int:
    timestamp(start_us)
    if type(real_hours) is not int or not 1 <= real_hours <= 720:
        raise ValueError('Invalid protection duration')
    if type(speed) is not int or speed not in {1, 5, 10}:
        raise ValueError('Invalid fixed server speed')
    return start_us+real_hours*HOUR_US*speed


@dataclass(frozen=True)
class Protection:
    beginner_until_us: int
    recovery_until_us: int = 0
    forfeited_us: int | None = None

    def __post_init__(self) -> None:
        timestamp(self.beginner_until_us)
        timestamp(self.recovery_until_us)
        if self.forfeited_us is not None:
            timestamp(self.forfeited_us)

    def active(self, at_us: int) -> Literal['beginner', 'recovery'] | None:
        timestamp(at_us)
        if self.forfeited_us is not None and at_us >= self.forfeited_us:
            return None
        if at_us < self.beginner_until_us:
            return 'beginner'
        if at_us < self.recovery_until_us:
            return 'recovery'
        return None

    def forfeit(self, at_us: int) -> 'Protection':
        timestamp(at_us)
        # A retry cannot postpone the first accepted hostile initiation.
        return replace(self, forfeited_us=min(at_us, self.forfeited_us)
            if self.forfeited_us is not None else at_us)

    def recover(self, at_us: int, real_hours: int, speed: int) -> 'Protection':
        end = protection_end(at_us, real_hours, speed)
        # Qualifying defeat is decided by the combat service, never a caller's
        # loss claim. A new qualifying event starts protection after forfeiture.
        if self.forfeited_us is not None and at_us < self.forfeited_us:
            raise ValueError('Recovery cannot precede recorded hostility')
        return Protection(self.beginner_until_us if self.forfeited_us is None else 0,
            max(self.recovery_until_us if self.forfeited_us is None else 0, end), None)


@dataclass(frozen=True)
class Party:
    world_id: UUID
    city_id: UUID
    account_id: UUID
    protection: Protection
    alliance_id: UUID | None = None


@dataclass(frozen=True)
class Authorization:
    denial: Denial | None
    relation_after: Relation
    attacker_protection: Protection

    @property
    def allowed(self) -> bool:
        return self.denial is None


def authorize(attacker: Party, defender: Party, relation: Relation, at_us: int,
              *, phase: Phase, visible: bool) -> Authorization:
    """Use current authoritative facts at each boundary, not a dispatch lease.

    A rejected dispatch has no protection/diplomacy effects. At arrival these
    are already recorded; rejection must not restore forfeited protection or
    roll back the diplomatic consequence of an accepted launch.
    """
    timestamp(at_us)
    if relation not in RELATIONS or phase not in {'dispatch', 'arrival'} or type(visible) is not bool:
        raise ValueError('Invalid hostility facts')
    denial: Denial | None = None
    if attacker.world_id != defender.world_id:
        denial = 'different_world'
    elif attacker.city_id == defender.city_id or attacker.account_id == defender.account_id:
        denial = 'self_target'
    elif not visible:
        denial = 'not_visible'
    elif attacker.alliance_id is not None and attacker.alliance_id == defender.alliance_id:
        denial = 'alliance'
    elif relation in {'non_aggression', 'allied'}:
        denial = 'treaty'
    else:
        denial = defender.protection.active(at_us)
    if denial is not None or phase == 'arrival':
        return Authorization(denial, relation, attacker.protection)
    consequence: Relation = 'war' if relation == 'war' else 'hostile'
    return Authorization(None, consequence, attacker.protection.forfeit(at_us))
