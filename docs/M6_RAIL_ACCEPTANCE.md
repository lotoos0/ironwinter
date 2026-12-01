# M6 rail acceptance — in progress

This records local evidence for the rail slice only. M6 and IRONWINTER1.0 are not accepted. The explicit rail world selector is now available in GM/API/CLI after the local rail preview gates passed; wider release gates remain. Existing M5 default and all retained snapshots remain unchanged.

## Verified

- Authored `rail-1`/catalog-v20 hash `8903e1f69d6113008ed4ce37679b9b0ed5939007946191e7c3930b1c461a6b98`: actual staffed/powered station, paid construction/repair and versioned capacities/condition/retry rules. No cheap production test override.
- Authenticated/idempotent/revision-checked build/repair/permission commands; exact paid city work; bounded recovery/cancellation; immutable edge provenance. Tests: `test_rail_api.py`, `test_rail_work.py`, `test_rail_permissions.py`.
- Private paginated tracks/history and remembered contacts; no foreign reservations, jobs, stocks/accounts or live hidden-city intelligence. Read-only projections do not advance checkpoints.
- Connected physical train routes, frozen accepted consent, actual carried food/fuel, prefix recall, damaged-track wait/recovery and hunger loss with once-only conserved trade settlement. Tests: `test_rail_shipments.py`, `test_rail_disruption.py` (explicit position/train/damage boundary fixtures; these cases alone are not normal acquisition proof).
- Normal paid single-owner station/train/connected roundtrip: `test_rail_progression.py`.
- Normal two-ordinary-player HTTP intercity trade: `test_rail_intercity.py`. Both players build coal/ore/steel/components/food/housing/power and paid stations/factories/posts. Paid Supply Crawlers scout the real route in both directions; remembered contacts are earned by arrival, not observation fixtures. A paid Freight Train is recruited, then actual owned armies receive units only after work completes. Seller pays19 real edges; buyer pays1. Quote rejects foreign-edge use before explicit buyer consent, then accepts it. Same dispatch key yields one mission; actual20-edge roundtrip delivers10000milli steel and seller claims7500milli credits.
- First successful normal world: `3d1b1b0c-6ab5-45a5-b8cd-f387c0633d5b`; Seller Forge `(168,58)`, Buyer Forge `(188,58)`, population120 each at simulation hour288; own edge counts19/1, minimum condition1000. Starting resources/prices/catalog/world positions are unchanged. This historical browser world used initial immutable-snapshot injection and an isolated test clock; latest normal regressions now create rail-1 through the real administrator API without catalog injection; operator only creates the world. No player/admin resource, unit, XP or observation grants; no artificial adjacency. This is finite evidence for Foundry/x1/seed46, not full faction/speed balance.
- PL actual browser paid reservation/cancel/history; EN390px layout without horizontal overflow and one main landmark; actual failed track read/retry succeeds (`tools/browser/rail-read-recovery.js`). Exact results in PROGRESS.md.

- Two ordinary browser sessions verified discovered-counterparty network grant/revoke, incoming/outgoing decisions and endpoint consent without network visibility; mobile PL390px fits.
- Paid UI repair after one explicit isolated499-condition boundary reserved1503steel/251components, worker restored1000 and immutable history retained499. No protected attack or public GM damage endpoint is claimed.
- Actual two-session UI offer/buy/dispatch/receive/claim delivered12steel for6credits over the normally recruited train's40steps; order7aaf263d-f142-4bf9-8c18-0d61274d8e85 has delivered12000/claimed6000/refund0. Missing permission correctly rejects the new quote; owner regrant/retry recovers.
- Cached-revision controls now wait for actual overview fetch; real delayed-response regression tools/browser/rail-refresh-controls.js passes. Exact failures, corrections and screenshots are recorded in PROGRESS.md.

## Final preview gates and activation

- Actual moving-train browser interruption passed: mission40770776-46c8-5f39-82db-5e419e7dc168 stopped at step19/tile187,58 on an explicit isolated499-condition boundary at the buyer-owned final edge. Both sessions hid delivery/return ETA and showed a track check. Buyer paid1503steel/251components to repair; at the second retry the train remained at step19, resumed a full leg and still delivered0. After the leg, order4df2b0bb-356a-4b78-adb9-1d855dd0e0c8 delivered12000 and seller claimed6000, refund0; mission subsequently completed40steps and army was stationed. No hostile action endpoint was introduced by this boundary fixture.
- Module transport failure/recovery passed in both Vite and the built localhost8080 application via tools/browser/rail-lazy-recovery.js: one real module abort, railway-specific error, other screens available, real reload and actual overview restored. Corrected the copied market error text in PL/EN.
- Full20-edge network reviewed in EN/PL at390x844 with no horizontal overflow and one main landmark.
- Explicit API/CLI activation and normal paid journeys pass without catalog injection. API creates publicx5, CLI developmentx10; normal progression covers x1. Role/idempotency/audit/default checks pass. These are selection/scope checks, not all-speed gameplay balance.
- GM browser created test worldb5507e7e-0cb0-4469-b229-5e5d4381e7d5 as developmentx5/v20, one creation audit; normal join opens the actual railway screen with honest unbuilt-station requirements. EN/PL selector retains the M5 default.
- Local main updated to schema0025 and healthy built API/worker/web. All26 existing catalog bindings preserved; backup/list validated. Subsequent built-browser GM creation/join verified new developmentx1 world8108f6ff-a2e7-4e43-8a59-f371ae90ac1b and compiled rail-module recovery. No public deployment or default promotion.

## Remaining full-game requirements

Protected hostile track interruption/interception remains dependent on M7 protection/diplomacy rules; isolated damage fixtures do not establish it. Full air logistics, field resupply if still outstanding, M7–M10 and release balance/load/security/restore gates remain required. No public deployment is authorized.
