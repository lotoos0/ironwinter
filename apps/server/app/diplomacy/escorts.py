"""Exact convoy consent and physical escort meeting policy.

Native callers must prove owned transport/army/catalog provenance, current
latest owner-issued consent and settled world events. These domain facts are
not request schemas or a player action. They do not launch/move an army, share
a private future route, grant cargo/supply control, settle escrow or resolve
combat. Native orders, provisioned movement and multi-owner field effects are
required before activation. Each defender's hostility/protection admission is
independent of this friendly receiving consent.
"""
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.diplomacy.hostility import RELATIONS, Party, Relation, timestamp
from app.diplomacy.interception import Transit, owner


@dataclass(frozen=True)
class Consent:
    id: UUID
    world_id: UUID
    convoy_mission_id: UUID
    convoy_city_id: UUID
    convoy_account_id: UUID
    provider_city_id: UUID
    provider_account_id: UUID
    issued_us: int
    revision: int
    allowed: bool

    def __post_init__(self) -> None:
        if any(not isinstance(value, UUID) for value in (self.id, self.world_id, self.convoy_mission_id,
                self.convoy_city_id, self.convoy_account_id, self.provider_city_id, self.provider_account_id)):
            raise ValueError('Invalid convoy consent identity')
        timestamp(self.issued_us)
        timestamp(self.revision)
        if type(self.allowed) is not bool:
            raise ValueError('Convoy consent requires a strict boolean')
        if ((self.convoy_account_id == self.provider_account_id) !=
                (self.convoy_city_id == self.provider_city_id)):
            raise ValueError('Conflicting convoy/provider city ownership')


@dataclass(frozen=True)
class Anchor:
    world_id: UUID
    convoy_mission_id: UUID
    convoy_army_id: UUID
    convoy_city_id: UUID
    convoy_account_id: UUID
    provider_mission_id: UUID
    provider_army_id: UUID
    provider_city_id: UUID
    provider_account_id: UUID
    consent_id: UUID
    started_us: int

    def __post_init__(self) -> None:
        if any(not isinstance(value, UUID) for value in (self.world_id, self.convoy_mission_id,
                self.convoy_army_id, self.convoy_city_id, self.convoy_account_id, self.provider_mission_id,
                self.provider_army_id, self.provider_city_id, self.provider_account_id, self.consent_id)):
            raise ValueError('Invalid escort acceptance identity')
        timestamp(self.started_us)
        if self.convoy_mission_id == self.provider_mission_id or self.convoy_army_id == self.provider_army_id:
            raise ValueError('A convoy cannot separately escort itself')


Denial = Literal['different_world', 'self_transport', 'consent_required', 'consent_changed',
    'hostile_relation', 'unavailable', 'identity_changed', 'not_colocated']


@dataclass(frozen=True)
class Decision:
    denial: Denial | None
    anchor: Anchor | None = None

    @property
    def allowed(self) -> bool:
        return self.denial is None and self.anchor is not None


def permission(provider: Party, convoy: Transit, consent: Consent | None,
               relation: Relation, at_us: int) -> Denial | None:
    owner(provider)
    timestamp(at_us)
    if relation not in RELATIONS:
        raise ValueError('Unknown escort relation')
    if provider.world_id != convoy.party.world_id:
        return 'different_world'
    if consent is None:
        return 'consent_required'
    if ((consent.world_id, consent.convoy_mission_id, consent.convoy_city_id, consent.convoy_account_id,
            consent.provider_city_id, consent.provider_account_id) != (provider.world_id, convoy.mission_id,
                convoy.party.city_id, convoy.party.account_id, provider.city_id, provider.account_id)
            or not consent.allowed or consent.issued_us > at_us):
        return 'consent_required'
    if relation in {'hostile', 'war'}:
        return 'hostile_relation'
    return None


def dispatch(provider: Party, army_id: UUID, mission_id: UUID, convoy: Transit,
             consent: Consent | None, relation: Relation, at_us: int) -> Decision:
    if not isinstance(army_id, UUID) or not isinstance(mission_id, UUID):
        raise ValueError('Invalid escort army/mission identity')
    denied = permission(provider, convoy, consent, relation, at_us)
    if denied:
        return Decision(denied)
    if army_id == convoy.army_id or mission_id == convoy.mission_id:
        return Decision('self_transport')
    if not convoy.present(at_us):
        return Decision('unavailable')
    assert consent is not None
    return Decision(None, Anchor(provider.world_id, convoy.mission_id, convoy.army_id,
        convoy.party.city_id, convoy.party.account_id, mission_id, army_id, provider.city_id,
        provider.account_id, consent.id, at_us))


def arrive(anchor: Anchor, escort: Transit, convoy: Transit, consent: Consent | None,
           relation: Relation, at_us: int) -> Decision:
    timestamp(at_us)
    if at_us < anchor.started_us:
        raise ValueError('Escort meeting precedes its acceptance')
    if ((escort.party.world_id, escort.mission_id, escort.army_id, escort.party.city_id, escort.party.account_id,
            convoy.party.world_id, convoy.mission_id, convoy.army_id, convoy.party.city_id, convoy.party.account_id) !=
            (anchor.world_id, anchor.provider_mission_id, anchor.provider_army_id, anchor.provider_city_id,
                anchor.provider_account_id, anchor.world_id, anchor.convoy_mission_id, anchor.convoy_army_id,
                anchor.convoy_city_id, anchor.convoy_account_id)):
        return Decision('identity_changed')
    denied = permission(escort.party, convoy, consent, relation, at_us)
    if denied:
        return Decision(denied)
    assert consent is not None
    if consent.id != anchor.consent_id:
        return Decision('consent_changed')
    if not escort.present(at_us) or not convoy.present(at_us):
        return Decision('unavailable')
    if escort.position != convoy.position:
        return Decision('not_colocated')
    return Decision(None, anchor)
