# M6 rail acceptance — in progress

This records local evidence for the rail slice only. M6 and IRONWINTER1.0 are not accepted. The explicit rail world selector remains unavailable until the outstanding browser gates pass. Existing M5 default and all retained snapshots remain unchanged.

## Verified

- Authored `rail-1`/catalog-v20 hash `8903e1f69d6113008ed4ce37679b9b0ed5939007946191e7c3930b1c461a6b98`: actual staffed/powered station, paid construction/repair and versioned capacities/condition/retry rules. No cheap production test override.
- Authenticated/idempotent/revision-checked build/repair/permission commands; exact paid city work; bounded recovery/cancellation; immutable edge provenance. Tests: `test_rail_api.py`, `test_rail_work.py`, `test_rail_permissions.py`.
- Private paginated tracks/history and remembered contacts; no foreign reservations, jobs, stocks/accounts or live hidden-city intelligence. Read-only projections do not advance checkpoints.
- Connected physical train routes, frozen accepted consent, actual carried food/fuel, prefix recall, damaged-track wait/recovery and hunger loss with once-only conserved trade settlement. Tests: `test_rail_shipments.py`, `test_rail_disruption.py` (explicit position/train/damage boundary fixtures; these cases alone are not normal acquisition proof).
- Normal paid single-owner station/train/connected roundtrip: `test_rail_progression.py`.
- Normal two-ordinary-player HTTP intercity trade: `test_rail_intercity.py`. Both players build coal/ore/steel/components/food/housing/power and paid stations/factories/posts. Paid Supply Crawlers scout the real route in both directions; remembered contacts are earned by arrival, not observation fixtures. A paid Freight Train is recruited, then actual owned armies receive units only after work completes. Seller pays19 real edges; buyer pays1. Quote rejects foreign-edge use before explicit buyer consent, then accepts it. Same dispatch key yields one mission; actual20-edge roundtrip delivers10000milli steel and seller claims7500milli credits.
- First successful normal world: `3d1b1b0c-6ab5-45a5-b8cd-f387c0633d5b`; Seller Forge `(168,58)`, Buyer Forge `(188,58)`, population120 each at simulation hour288; own edge counts19/1, minimum condition1000. Starting resources/prices/catalog/world positions are unchanged. Only initial immutable-snapshot injection and isolated paused/advanced test clock are harness controls; operator only creates the world. No player/admin resource, unit, XP or observation grants; no artificial adjacency. This is finite evidence for Foundry/x1/seed46, not full faction/speed balance.
- PL actual browser paid reservation/cancel/history; EN390px layout without horizontal overflow and one main landmark; actual failed track read/retry succeeds (`tools/browser/rail-read-recovery.js`). Exact results in PROGRESS.md.

## Required before rail preview exposure

- Actual browser repair quote/reservation/completion and history.
- Discovered-counterparty grant/revoke and private incoming/outgoing views through the real UI.
- Normal intercity train delivery through two ordinary browser sessions, plus broken/disallowed network behavior and truthful recovery/ETA.
- Railway lazy-load failure/recovery and final PL/EN responsive review.

Protected hostile track interruption/interception remains dependent on M7 protection/diplomacy rules; isolated damage fixtures do not establish it. Full air logistics, field resupply if still outstanding, M7–M10 and release balance/load/security/restore gates remain required. No public deployment is authorized.
