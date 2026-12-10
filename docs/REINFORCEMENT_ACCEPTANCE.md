# Reinforcement and escort acceptance

Status at 2026-12-10: recipient reinforcement-consent service and immutable native
history plus provisioned native order acceptance implemented in source0041. No selectable reinforcement source, public
permission/dispatch endpoint, UI or deployed defensive participant is enabled.
Main remains0039/33worlds. Full M6/M7 and IRONWINTER1.0 remain incomplete.

## Recipient consent

The receiving city owner explicitly permits one other same-world provider city.
Rail access, supply permits and a friendly/allied relation do not substitute for
this grant. Provider ownership of its troops is unchanged. Current hostile/war
relations reject grants and effective admission; revocation remains available.
Friendly grants do not forfeit either player's protection. The frozen future
reinforcement policy has a provisional32active-grant limit per recipient city;
current tests use an explicit source fixture and a reduced one-slot race case.
No authored catalog is changed or promoted by this implementation.

`reinforcement_permissions.set_permission` runs through the ordinary authenticated
account/world command transaction. Membership, owned recipient, known provider,
same-world scope, strict boolean, expected revision, hostile relation and latest
grant quota are validated. Exact command replay reads its receipt, including
after revocation, and cannot resurrect the right. Desired-state no-ops do not
append history or advance the clock revision. `permitted` checks current policy,
identities, relation and the latest immutable grant before returning evidence.

Native composite foreign keys bind both city/account identities and the world
catalog. History cannot be updated/deleted. Retained and separately empty schema
upgrade/check to0040 pass. Seven consent regressions cover real transactions,
protection preservation, repeat/no-op/revoke, war, precise quota and two-session
contention, native provider-account forgery, unknown/cross-world privacy,
legacy gates and stale/strict validation; shared20cases pass. This does not prove
a deployed army, combat participation, convoy escort or normal paid progression.

## Remaining implementation

1. Wire actual physical approach/arrival to the immutable provider army,
   recipient and native consent, without ownership transfer, teleport or
   automatic alliance/rail/supply permission. Current source-only launch reserves
   actual approach/hold/return but settlement deliberately fails closed before
   any step; it must never execute as an ordinary scout.
2. Explicit stationary defense, owner recall/host dismissal/revocation return,
   real supply/attrition and same-time event ordering. Preserve journey identity,
   goods and physical return after interruption or loss.
3. Multiple owned defensive contributors with correct per-army faction,
   commander, supply, casualties, rewards/custody and private replay. Existing
   single-owner Side cannot be populated by merging foreign stacks under one
   owner's bonuses or applying their losses to its garrison.
4. Physical convoy escort using validated transport/co-location and explicit
   consent; retain separate providers, supplies, loss and command authority.
5. Authenticated private API/PL/EN controls, read/stale/uncertain errors,
   concurrency/restart/retained/default tests, real paid multi-account progression
   and browser/mobile evidence before any source selection/operator activation.

Full alliance membership/roles/invitations/permissions/shared intel/treasury and
infrastructure, chat/moderation and remaining M8–M10 remain separate requirements.

## Accepted order and provisioning checkpoint

Source0041 adds full native mission/provider/army/catalog/recipient/permission
identity, accepted route hash and native recipient coordinates. Insertion checks
an initial outbound reinforcement mission, current allowed scoped grant and
source bounds; update/delete is forbidden. `reinforcement_dispatch` validates
current relation/consent ID and risk confirmation, then reserves actual supplies
through the existing launch service and stores acceptance in the same transaction.
The provider keeps ownership. Provisional source defaults are16active orders and
86400simulation seconds maximum station time; author explicit frozen values in
any future selectable catalog. They are not a change to any retained world.

Planning uses existing physical road/air/authorized-track capabilities and
approach/station/return supply calculation independently of hostile interception
policy. Actual internal launch tests use explicit source/initial-force fixtures
and roll accepted journeys back; they do not prove physical arrival or normal
paid progression. Six launch cases plus shared consent/interception/catalog
regressions pass42cases. Full command receipt/API/PL/EN controls, native forgery
boundaries, moving/stationary runtime and multi-owner defense remain required.
