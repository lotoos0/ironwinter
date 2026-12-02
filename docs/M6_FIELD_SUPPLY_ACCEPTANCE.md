# M6 field-army supply

This slice is in implementation, not accepted. Existing physical outpost deliveries are preserved; they do not prove that a moving field army can receive supplies. IRONWINTER1.0 still requires the complete field-supply path and protected multiplayer interactions.

## Physical meeting rules

The courier carries a player's selected food/fuel plus its own paid journey provisions. Dispatch fixes a recipient mission, physical tile, arrival stage and timestamp. Planning examines a bounded chronological set of future recipient arrivals. A courier may wait on approach within a versioned limit; that time consumes its real provisions. Return weather starts at the actual meeting time. Existing travel-1/rail-travel-1 plans and rail consent remain unchanged.

Handover requires the recipient to actually reach the accepted meeting under the same authorization and mission identity. It must not chase a changed destination or deposit into a vanished/recalled/destroyed target. Unaccepted supplies remain on the courier for physical return. Food takes priority over fuel; existing recipient cargo/equipment/personnel cannot be displaced. Existing fractional stock is retained exactly. Feeding cannot undo starvation casualties incurred before meeting. Allied recipients require explicit M7 permissions; ownership alone must not grant access to another player's private armies or missions.

## Current evidence

- app/exploration/travel.py adds plan_rendezvous without changing existing plan_travel callers or serialized plan shapes. It rejects unreachable meetings or excessive approach waits, accounts for paid waiting and recomputes return timing from the actual meeting.
- app/logistics/supply.py implements strict bounded rules, physical Arrival/Rendezvous selection and conserved whole-milli exchange into exact recipient inventory numerators. Invalid input fails before inventory mutation. Unexpected route errors remain visible.
- test_field_supply.py covers real authored air courier/ground recipient geometry, wait cost/limits, zero-wait compatibility, return weather, actual rail paths/off-track rejection, bounded work, invalid chronology, immutable-meeting validation, partial/full cargo space, fractional conservation and strict invalid input rejection.
- Local exact-source tests: field supply, existing travel and aircraft kernel24passed0.30seconds. Ruff passed; explicit-config strict mypy131source files passed. Docker field/travel/air/rail-routes/recall regression37passed11.29seconds, existing Starlette/AnyIO warning only.

## Persistent application and HTTP integration

Explicit preview field-supply-1/catalog-v21 adds bounded per-world field rules to the immutable rail snapshot. GM/API world creation and local operator CLI can now select it for new worlds; existing snapshots/defaults remain unchanged. Migration0026 adds scoped courier/recipient foreign keys and immutable meeting identity/once-set settlement history. Both retained test-database upgrade and a fresh isolated database migration passed; alembic check reported no model differences. The local main runtime was subsequently upgraded to0026 with retained catalog bindings verified; see the dated activation evidence below.

The authenticated supply quote/dispatch services reserve both courier provisions and actual food/fuel cargo, protect civilian food, stamp existing rail consent where applicable and retain immutable recipient stage/route identity. Shared world ordering processes real recipient arrivals/combat/recalls before same-time courier handover. Only actual co-location at the accepted stage/time may transfer supplies. Acceptance respects remaining provision demand and free capacity after live cargo/equipment/personnel. Fuel can remove the new leg's shortage penalty at that boundary; no elapsed movement or prior starvation is erased. Recalled/lost/missed/full deliveries retain exact physical loss/return behavior. Private mission views include only the caller's supply receipt.

Tests use the real authored source snapshot and explicitly labelled owned-army/shortage boundaries; they are not paid recruitment or browser evidence. Eight service cases and four HTTP cases cover actual transfer, forced adverse UUID ordering, same-time competing couriers, fuel restoration, normal return, both recalls, loss/full receiver, immutable identity/receipt, owner scope, CSRF, strict inputs/revision/stock rejection, private read-only projections, old-world inactivity and atomic interruption/retry. Combined supply/kernel/recall/rail-disruption/market regression42passed68.81seconds. Configured strict mypy135source files, Ruff,2Node locale tests,8Vitest tests, generated API and TypeScript/Vite848build passed. Known dependency directive/chunk warnings remain.

## Required before full M6 acceptance

The PL/EN UI, paid progression, blocked train and separate-worker journey below now have finite evidence. Actual equipment/personnel and cross-world linkage boundary coverage and explicit selector/retained-world preview gates now pass; see below. Same-owner supply is implemented; cross-player friendly/allied permissions retain the M7 dependency and may not bypass private authorization. This is not completed M6 or1.0; protected interception and M7–M10 remain required.

## PL/EN interface and normal paid progression

World Map mission cards offer Plan supply delivery only for eligible active recipients in an enabled world. The form selects a real stationed courier, parses optional zero/PL comma/EN dot quantities exactly, displays actual per-world limits, meeting stage/time, courier provisions, full source reservation, cargo capacity and consequences. Actual command/stock/catch-up/read/refresh/expiry states block dispatch. It uses the existing persistent command retry envelope and clears only after confirmed success. Private courier cards distinguish loaded, handed-over, undelivered and physically returned goods. Recalled/lost/full/missed/delivered receipts remain visible after return. CityView exposes validated immutable field_supply_rules; no client invents limits or balances.

test_field_supply_progression.py develops a normal ordinary Foundry city from authored resources, pays for industry/station/actual two track edges, trains/transfers a Freight Train and Supply Crawler, and dispatches a real journey. The only explicit synthetic gameplay boundary damages the second edge after dispatch; it does not fabricate units, research, stocks, positions or a cheap catalog. Natural waiting consumes the train's carried provisions. Actual HTTP courier dispatch meets the blocked train and supplies141milli food/562milli fuel. A newly started Python worker process performs the durable handover. Actual paid repair restores the track; both armies return and the receipt stays fixed. Focused test passed1case35.38seconds. The current regression uses actual field-supply-1 administrator selection without catalog injection; its original isolated-run evidence below predates activation.

Actual browser verification on its retained public test world0fe463cd-2e21-485e-8c09-5be0200acc06 used the same ordinary account and paid armies. Main runtime/data/default were untouched. New actual UI train missiond262901c-f956-5d93-8c3a-0938d66414e7 waited at167,58 after one explicitly isolated499-condition track boundary. English quote/dispatch created courier1a397f5d-a1a9-5e10-abce-1298a7fc30ab with1002milli food/10000milli fuel. Before the meeting the real receipt stayed pending/empty; actual arrival accepted141food/562fuel. Remaining861food/9438fuel physically returned, as shown in the EN desktop/mobile card and durable mission inventory.

Polish390x844 form accepted1,5food and zero fuel and dispatched courier01290e1d-6b15-593d-a7c0-6639281f4449. Actual Recall turned it at the next boundary, accepted nothing and returned all1500milli food. Actual paid UI repair2f519723-82f3-5915-b464-c1abeb701e43 restored the edge to1000. Both couriers and the train completed without destruction; delivered/recalled receipts remained unchanged. PL/EN mobile checks required no horizontal overflow and one main landmark; saved delivery/return cards were visually inspected.

Permanent tools/browser/field-supply-quote-recovery.js aborts a real quote read, verifies error and unavailable dispatch, removes the fault and requires actual Try again recovery. Executed result statuspassed/abortedReads1. No API bodies or balances were mocked. Temporary helper failures (wrong Retry label, a retained zero-valued fuel-key assumption, and an ambiguous unscoped World map button) were corrected against real UI/state; they are recorded in PROGRESS.md, not counted as passed attempts. Final corrected mobile read passed after re-login without new game commands. Temporary browser/API/Vite were stopped before further DB tests.

Verification: configured strict mypy135source files and Ruff passed; generated API/types,2Node locale checks,10Vitest tests and TypeScript/Vite850build passed (known dependency directive/chunk warnings retained). Actual browser screenshots are ignored local artifacts under output/playwright. The compiled local preview was subsequently activated as recorded below; full M6 acceptance is not claimed.


## 2026-12-02 — Explicit same-owner field-supply preview activation

GM/API/local operator CLI now accept field-supply-1 for new worlds; the default remains civic-progression-1. Removed source-catalog injection from service and normal paid progression tests. Two activation cases verify actual audited/idempotent public x5 selection, ordinary-player join and GM/time denial, unchanged default and every retained test-world binding, plus actual local CLI development x10 selection. Six additional adversarial boundary cases verify real handover with occupied goods/equipment/personnel and fractional provisions, exact 37milli/full capacity, same-account cross-world quote/dispatch denial without balance mutation, and native recipient/courier world foreign-key enforcement. Explicit boundary fixtures are not normal acquisition evidence.

Final pre-interruption Docker command: docker compose run --rm test .venv/bin/pytest -q tests/test_field_supply_activation.py tests/test_field_supply_boundaries.py tests/test_field_supply_api.py tests/test_field_supply_service.py tests/test_field_supply_progression.py tests/test_rail_activation.py completed23passed74.74seconds, existing Starlette/AnyIO warning only. Focused new boundary suite previously6passed14.47seconds. Ruff and configured strict mypy135files passed. Regenerated OpenAPI/client types;2Node locale tests,10Vitest and TypeScript/Vite850 build passed. Main530.81kB/160.14gzip; known dependency directive/chunk warnings remain.

Before updating the local main stack, created an ignored custom pg_dump archive of1,569,712bytes and validated its pg_restore listing; this is not a full restore drill. docker compose up --build --wait web api worker rebuilt the local runtime and migration0026 applied. API ready, alembic check with no operations, and main0026 were independently verified. All27 pre-existing sorted world ID/catalog pairs matched byte-for-byte before/after migration, SHA256c504551f143fcfdf9365ed68b31f196c684820998e82b00f66e6b61b7e6f4c2a. No old snapshot/default changed.

Actual built localhost8080 browser verified the PL field-supply option and unchanged selected M5 default, switched to EN and verified the translated option, then normally created Field Supply Local Preview x1 2026-12-01, world3d324705-a3c1-434d-811f-1ee7ecf5923c. Actual POST201 and normal Foundry join created Field Supply Local City. City/map displayed real initial state and no missions; no grants, recruits or synthetic gameplay were used. This is selector/join evidence; the paid field-delivery browser evidence above remains separate.

A usage-limit automatic approval review failure prevented the final SQL/cleanup command from executing on2026-12-01; it was not a safety rejection or a passed check. Resumed2026-12-02: preserved working source, started stopped Docker Desktop, confirmed running healthy API/db/Redis and loopback-only8080, main0026 and no Alembic differences. Independent SQL proved exactly one world_created audit, zero missions, only the normal garrison,28total worlds, and all27 retained ID/catalog pairs unchanged with exactly the one expected addition. Browser CLI reports field-main is not open; no temporary source API/Vite was started. Documentation script initially stopped at README's pre-existing non-UTF8 encoding; resumed with encoding preservation, without changing game code. No user data deleted/reset or external push/public deployment.

Changed: world schemas/operator choices, GM option/PL-EN labels, generated API/types, existing service/paid progression tests, new activation/boundary tests; API/CONTENT_CATALOG/DATABASE/DECISIONS/ROADMAP/M6_FIELD_SUPPLY_ACCEPTANCE/PROGRESS/README. Full M6 and1.0 remain incomplete. Next implement M7 explicit friendly/protection/diplomacy foundations required by cross-player field supply and legal interception; retain M6 acceptance open until those integrate. M7–M10 remain required. Do not treat this local finite preview as full release acceptance.


## Friendly recipient integration (2026-12-02, source-only v22)

Foreign recipients now require actual exact-mission/supplier-city consent at
quote, dispatch and physical meeting. Source HTTP permission commands/read lists
and minimal recipient discovery are authenticated and party-scoped. Accepted
couriers retain immutable original permit provenance through migration0028.
Revoke prevents handover and cargo returns physically; renewed explicit consent
can authorize the fixed meeting without changing original provenance. A late
revoke never reverses completed transfer. Existing v21/own-army behavior remains.

Boundary tests prove actual ordinary-player HTTP handover/return, revoke/renew,
private lists, strict auth/input, stale quote rejection without debit/deployment,
conserved cargo and immutable/native FK provenance. Explicit source/army/nearby
city/shortage fixtures are not normal paid foreign or browser acceptance. Source
v22 remains unselectable until PL/EN UI and actual normal paid two-party/browser
acceptance. Protected interception and complete M7 permissions/diplomacy remain
required; full M6/1.0 is not accepted. Exact executed suites/results are in PROGRESS.


## Friendly supply UI evidence (2026-12-02)

Real PL/EN controls issue/revoke consent for one own active mission and a
remembered discovered supplier. Party-scoped history and minimal shared-recipient
selection connect to the existing physical quote/dispatch/receipt UI. Errors,
refresh/catch-up/expiry/uncertain commands block mutation; current consent is
still checked server-side. The recipient list is never a foreign army browser.

Actual two-session source-fixture browser journey: EN grant and foreign dispatch,
61milli food handed over,939milli physically returned; second UI courier followed
by PL mobile revoke hands over nothing and returns all1000milli. Real recipient
transport abort/retry blocks a cached quote and recovers without response mocks.
PL/EN390x844 views have no horizontal overflow and saved screens were inspected.
Synthetic source/army/nearby-city/intelligence/shortage boundaries are explicit;
this is not normal paid foreign or world-selector acceptance. Next complete that
ordinary-player paid/restarted-worker/browser path before source activation;
protected interception and all broader M7–M10 remain required.


## Normal paid two-player acceptance (2026-12-02)

New test_friendly_supply_progression.py develops two ordinary Foundry cities at
real prices, trains/transfers real crawlers and a freight train, completes both
reciprocal scouting trips and verifies remembered contacts. The recipient owner
commissions eight paid track edges. Only an explicit post-dispatch499-condition
track-damage boundary is synthetic; source v22 is injected only at creation
while its operator selector remains gated. No units/resources/research,
observations or city positions are granted or moved.

The supplier's returned paid scout crawler receives explicit exact-mission
consent, dispatches normal HTTP cargo and reaches the naturally depleted train
from its actual distant city. A NEW Python worker process consumes durable
missions/consent/inventories at meeting. Delivered case accepts312milli food and
1248milli fuel; after actual paid repair both armies return, leaving688food and
8752fuel physically returned. Revoked case accepts nothing and returns all cargo.
Original permit/receipt stay immutable; no admin grants. Both cases pass in
115.54seconds. Actual source selection remains an explicitly labelled isolated
creation fixture, not normal operator/activation evidence.

Actual two-session browser on the retained paid world repeats real train
dispatch, same explicit track damage, EN discovered-supplier grant, foreign quote,
recipient-read abort/Try again, paid courier dispatch and new-worker handover.
Owner pays for repair through actual Rail UI, both units return and PL/EN mobile
receipt shows conserved quantities. PL late revoke cannot reverse accepted312/
1248. No API bodies or balances are replaced. Earlier synthetic-city browser
separately covers pre-handover revoke; the new paid HTTP regression covers that
case without army/position/resource fixtures. Details/IDs and finite scope are
recorded in PROGRESS.md.

Visual review found a stale owner-only warning in the otherwise functional
foreign form. Conditional PL/EN warning now matches the world's friendly rules;
old snapshots retain their own-army explanation. Actual new form checks in both
languages and the permanent recovery helper guard against the stale claim.
The extra normal paid patrol used for text verification was recalled through UI
and physically returned; no pending mission remains in that browser world.

Remaining before v22 preview activation: actual GM/API/local CLI selector,
unchanged-default/retained-world gates and compatible local runtime migration
with backup. Source hashes and all old worlds remain unchanged. Full M6 still
requires legal protected interception and its remaining M7 diplomacy/protection
foundations; this finite slice is not complete M6 or1.0 acceptance.


## Explicit v22 preview activation (2026-12-02)

GM/API/local CLI can now select friendly-supply-1 for new worlds, with default M5
unchanged. Normal paid two-player and default-cap boundary tests use actual
operator API selection without a catalog override. Reduced-quota tests remain
explicit isolated boundaries. Both v21 and v22 activation cases prove audited
idempotent public x5 creation, ordinary join/time/world denial, unchanged default
and every retained test-world binding, plus actual development x10 CLI creation.
Combined activation/permission/HTTP/paid progression17cases passed166.74seconds.

Backed-up local main upgrade0026→0028 retained all28 old bindings byte-for-byte.
Built localhost8080 GM verified unchanged selected M5 default, PL/EN preview
labels, actual development x5 creation and normal Foundry join. New world
7f55b1bf-7d83-47fd-bed5-791620f247c5 has exactly one creation audit, zero missions
and only normal initial garrison; empty UI mutation controls are disabled. PL
390x844 has no horizontal overflow/duplicate main and screenshot was inspected.
This is actual selector/join evidence, separate from the paid source journeys.
Main remains loopback-only, default/world data preserved. Full M6 acceptance
still requires protected physical interception and M7 diplomacy/protection.
