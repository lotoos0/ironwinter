# IRONWINTER implementation status

## Resume here

IRONWINTER 1.0 is multiplayer-only. Retain lone-player PvE on multiplayer servers, independent x1/x5/x10 clocks and isolated audited development controls. Solo and full AI civilizations are in [POST_RELEASE.md](POST_RELEASE.md). See [ROADMAP.md](ROADMAP.md) and [DEFINITION_OF_DONE.md](DEFINITION_OF_DONE.md) for all gates.

The [complete historical log through c7c3a8a](PROGRESS_ARCHIVE.md) preserves commands, failures, fixes and earlier acceptance evidence. Search by milestone, file or feature when needed. Historical in-progress handles and old rollout instructions are records of past sessions. Verify current Git state, test processes, schema and world bindings before relying on them.

## Release status

| Stage | Verified progress | Open work |
| --- | --- | --- |
| M0–M5 | Local acceptance through civic-progression-1 | Release-wide balance, regression and browser coverage |
| M6–M7 | Feature complete locally on v31, including trade, transport, combat, interception, support, escorts, alliances, chat and moderation | Sustained mixed traffic and release regression |
| M8 | Feature complete locally, including audited scenarios, grant isolation, revocation and lone-player paid PvE | Full GM release audit and recovery rehearsal |
| M9 | Feature complete locally, including active competition, quests, weighted standings, archives, medals and successor | Wider balance sampling under real player decisions |
| M10 | Worker monitoring, crash drills, restore, runtime dependency audits and load probes | Repeatable capacity, full E2E, security, accessibility, assets and operational release gates |

The last documented main rollout was 0039 with 33 worlds. Isolated verification reached 0064. Preserve catalog bindings and defaults. Public deployment requires separate authorization.

## Current work

### M6–M9 local feature checkpoint

The explicit v31 catalog meets the local functional milestones in ROADMAP.md.
No main database changes, public deployment or M10 acceptance. Keep the existing default and all earlier bindings.

- M6 and M7. Rechecked settlement, partial loss and retry, friendly supply, rail, air, interception, protection, diplomacy, chat and moderation alongside the previous paid multi-account and browser evidence.
- M8. Extended test_season_api.py to revoke a GM role within the existing authenticated session. Development medals disappeared, private rankings and the successor were inaccessible, and a previously successful admin command could not be replayed after revocation.
- M9. Extended test_season_competition.py to run four active players in two competing alliances on three maps. The initial script tried locked plot 8. The corrected script upgrades existing housing and preserves the actual command-center requirement. Both sides paid for orders in every phase. Extended test_factions.py with v31 carrier training, refinery output and 1,000 paired combat comparisons. See BALANCING.md for results and limitations. No gameplay parameters changed.

Verification used the isolated Docker test database. Two regression groups passed 69 and 74 tests. The faction suite passed 28. The final rerun passed all four cases covering agreement on team ranks and GM revocation. Ruff passed for all three changed tests. Existing Starlette test client deprecation warning remains. See TESTING.md for the commands. Next work is M10 release verification, including mixed-load capacity, recovery, security, responsive UI and asset checks.

### M6–M9 competition through the season cutoff

Extended test_final_winter.py and test_strategic_objective.py to v31. Added test_season_competition.py. Four ordinary accounts joined at successive phase boundaries over 90/120/180 days. The last entrant overtook three inactive rivals. A 120-day two-alliance tie broke 90 to 60 and remained frozen after departure. Paid deposit holdings reached the 2,500 cap. A paid raid defense unlocked its Final Winter claim once. Four position rotations recovered all 16 depleted cities without grants. Black Oil ended with 18.4% less food on average on seed 1213. See BALANCING.md, balance/M9-final-winter-recovery.json and TESTING.md for evidence and limitations.

Isolated Docker pytest -q batches passed 12 (final winter and clock), 2 (strategic objective), 11 (staggered competition and both season API files) and 4 (rotated recovery). Existing Starlette warning. Ruff passed on the three changed tests. Public-mode fixtures control seed, time and invitation contact. No main rollout, new mechanics or balance changes. Active sustained rivalry, varied maps and fuel/armor tradeoffs remain unmeasured. Keep full release acceptance open.

### M6–M9 public multiplayer catalog v31

Explicit multiplayer-1 selection for new public or development worlds through the GM panel, API and CLI. Default ruleset, earlier world bindings, database schema and v29/v30 selection restrictions retained. V31 uses the existing alliance gameplay with 90–180 day seasons (default 120) and approved victory weights. Updated game-data, server world creation, rollover and standings, PL/EN web views, generated contract and tests. The worker archives the original standings. Operator rollover preserves clock mode, speed, duration and frozen catalog. No main rollout or external deployment.

Isolated iwpublic31 stack, Edge via Playwright. GM created a public x5 season in Polish without manual clock or seed options. The joined operator could not see time or resource forms. Signed out and registered a separate ordinary player. Joined a second city, read both ranking rows, verified English mobile diplomacy at 390px, created Winter Pact and saw leader and treasury controls without GM navigation. Initial signed-out session and a logout-time operator lag poll returned 401. Stopped the stack, retained its volume.

Docker pytest -q batches passed for chat, alliance API, intel, treasury, scenario seed, season and Final Winter (15), multiplayer season creation, scoring and public rollover (4), CLI public selection, support catalog and diplomacy activation (34), four-faction PvE, quest research and season boundaries (23). Existing Starlette warning. Ruff, mypy app (222 files), pnpm api:generate, npm test (17) and npm run build passed with existing bundler warnings. Public seasonal tests accelerate elapsed simulation time directly. Browser uses the actual running clock.

Additional regression batches passed for season archive, scenario seed and legacy expedition (7), battle report/skirmish authorization, alliance service and attack waves (15). A two-city paid construction scores 60 on v31 and 4 on v30, both retained after concurrent rollover. Docker pytest -q tests/test_chat_live.py tests/test_escort_paid_combat.py tests/test_paid_attack_waves.py -k "not development_alliance_preview" passed 10 in 545.56s. Three earlier v30 development cases were deliberately excluded. Public-mode ordinary accounts now use authored v31 selection for real Redis chat, six convoy combat cases and paid wave attacks. Combat retains clock and seed fixtures. See BALANCING.md for the seeded opening sample. Broader competitive outcomes and late-season recovery need longitudinal evidence before full balance acceptance.

### M6–M9 paid seasonal interception

Expanded test_escort_paid_combat.py on authored development v30. Docker pytest -q tests/test_escort_paid_combat.py::test_development_alliance_preview_paid_interception passed 3 in 144s with the Starlette warning. Ruff passed. Three distinct faction combinations cover all four factions, escort present at x1/x5 and still approaching at x10. Verified recruitment, eligibility, owner-only replay where admitted, settlement and the single buyer refund. Seed, clock and encounter timing remain controlled. Updated TESTING.md and ESCORT_ACCEPTANCE.md. Public selection remains gated. Continue ordinary-player multi-account and operator acceptance before release.

### M6–M9 GM and multiplayer season transition

Isolated iwseason Compose stack, real worker and Edge via Playwright. Created a manual x1 alliance-1 world in the Polish GM panel, checked public fallback, advanced 90 days twice across three worlds and confirmed rollover in English and Polish. Joined fresh cities in both successors. City.tsx, Standings.tsx and locales.json now separate archived standings from live cache entries and label the final table. Rebuilt web and verified archived city rows in EN at 1280 and PL at 390, empty alliance scope and fresh third-world live ranking. Width 390 on mobile. One operator in browser. Stopped isolated stack without removing its volume.

Extended test_season_api.py with two operators, remembered contact fixture, alliance chat and treasury deposit, departure privacy, successor isolation and original records after concurrent rollover. Docker pytest -q tests/test_season_api.py tests/test_chat.py tests/test_alliance_treasury.py passed 7 with Starlette warning. Ruff, Docker web build and npm test (17) passed. No public activation or main DB change. Next verify ordinary multiplayer catalog access and broader multi-account gameplay, GM scenarios and seasonal balance.

### M6–M9 combined development catalog

Added game-data/catalog-v30.json, alliance-1, using the existing 50-member policy on top of support-1. Updated content loading, creation schema/service, operator bootstrap, GM selector, PL/EN and generated API types. Explicit development selection only. No migration, default change, public activation or main rollout.

Docker test DB: pytest -q tests/test_support_catalog.py tests/test_diplomacy_activation.py tests/test_season_api.py passed 34. Support catalog rerun passed 9 including the new reciprocal policy substitution case. Verified x1/x5/x10, admin and public restrictions, CLI, archived membership, competing rollover and clean successor via authored rules. Alliance service and selected paid escort tests passed 5. The seasonal development combat scenario uses admin accounts, seed 9157 and real paid forces, with clock and meeting fixtures. Ordinary-player mid-patrol alliance cases still inject the catalog in public-mode test worlds. Final preview and mid-patrol rerun passed 3 after separating client and mission cleanup. mypy app (222 files), Ruff, pnpm typecheck, npm test (17) and npm run build passed. Existing Starlette and bundle warnings remain.

M6–M9 remain open.

### M10 escorted interception under load

Ran the five-world replica chat procedure with IRONWINTER_CAPACITY_COMBAT=1, CONVOY omitted and 100 active clients. Combat replaces cancellation cycles. Seed 9157, internal alliance rules and accelerated setup through 45 seconds before interception. Real recruitment, scouting, war, escort and dispatch. At x1 over 121s, five interceptions settled at planned timestamps, 15 owned replays matched, 30 foreign report/replay pairs returned 404, and each buyer received one refund. Verified troop counts and wounds, 85 builds and 680 chat histories. Peak lag 3.734s, sampled connections 85, city/map p95 110.7/114.6ms. No logged HTTP 500 or pool rejection. Stopped isolated stack.

Shared setup in test_relations_api.py and test_escort_paid_combat.py, probe in test_capacity_probe.py and capacity_combat.py. Ruff passed. `pytest -q tests/test_relations_api.py tests/test_escort_paid_combat.py` passed 11 with the existing Starlette warning. Next repeat with 50 clients, broaden scenarios and continue multiplayer release integration.

### M10 concurrent convoy dispatch

Split paid preparation from launch in tests/test_market_api.py. Added tests/test_market_dispatch.py and reused its barrier race in tests/test_capacity_probe.py. Ruff passed. `pytest -q tests/test_market_dispatch.py tests/test_market_api.py tests/test_rail_shipments.py` passed 11 with the existing Starlette warning. Ran the [replica convoy procedure with DISPATCH](TESTING.md) twice on five seed-46 alliance fixture worlds. In each run 20 simultaneous submissions produced five outbound missions, five identical retries and ten expected 409s. Checked private mission IDs, committed receipts, cargo, deployment and provisioning against the quote.

| Clients | Traffic s | Mines | Chat histories | Accepted or replayed / rejected max ms | Peak lag s | Peak sampled DB connections |
| --- | --- | --- | --- | --- | --- | --- |
| 50 | 120.1 | 40 | 320 | 660.1 / 753.6 | 1.992 | 63 |
| 100 | 121.7 | 90 | 720 | 1197.5 / 1201.3 | 4.250 | 80 |

No logged HTTP 500 or pool rejection. Stopped isolated stacks. These are simultaneous submissions for one order per world. Independent simultaneous orders, combat under load and longer sustained traffic remain open.

### M10 physical convoy returns

Extended tests/test_market_api.py and tests/test_capacity_probe.py. The two-player HTTP case now follows dispatch through return with clock advances. Ruff passed. `pytest -q tests/test_market_api.py tests/test_rail_shipments.py` passed 10 with the existing Starlette warning. Ran the [replica convoy procedure with RETURN](TESTING.md) twice on five seed-46 alliance fixture worlds. The native queue advanced through delivery during setup. The final return step ran at x1 under load. Both runs verified five original owners' crawlers deployed before return and stationed on the final home tile at the exact planned time, no cargo duplication, and zero additional sale payout.

| Clients | Traffic s | Mines | Chat histories | City / map / buy p95 ms | Peak lag s | Peak sampled DB connections |
| --- | --- | --- | --- | --- | --- | --- |
| 50 | 120.0 | 40 | 320 | 44.0 / 53.2 / 291.6 | 2.031 | 63 |
| 100 | 121.3 | 90 | 720 | 206.7 / 237.9 / 612.7 | 3.427 | 79 |

No logged HTTP 500 or pool rejection. Stopped isolated stacks. Arrival and return were measured in separate windows. Next cover combat under load and simultaneous dispatch. No sustained full-trip or M10 acceptance.

### M10 physical delivery under mixed load

Extended tests/test_capacity_probe.py and shared paid dispatch in tests/test_market_api.py. Ran [the replica chat procedure with CONVOY](TESTING.md) on five seed-46 alliance fixture worlds. The first setup hit catchup_pending during joins. Setup now waits for locks and checks the due event queue. A second run exposed missing food and fuel in the expected ledger. Final checks include the quoted supplies. Ruff passed and `pytest -q tests/test_market_api.py tests/test_rail_shipments.py` passed 10 with the existing Starlette warning.

| Clients | Traffic s | Mines | Deliveries | Chat histories | City / map / buy p95 ms | Peak lag s | Peak sampled DB connections |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 50 | 120.0 | 40 | 5 | 320 | 51.0 / 72.4 / 182.5 | 2.118 | 61 |
| 100 | 121.6 | 90 | 5 | 720 | 174.5 / 197.1 / 514.8 | 3.817 | 80 |

Each final run verified 40 cancelled trades plus five physical arrivals at exact simulation timestamps and 7500 milli credits collected once per 10000 milli steel shipment. No logged HTTP 500 or pool rejection. Stopped isolated stacks. Carrier production, dispatch and accelerated staging precede measurement. Full return, dispatch bursts and combat under load remain open. No source activation or full M10 acceptance.

### M10 chat under construction and market traffic

Used the [replica trade procedure with CHAT](TESTING.md), 500 accounts and five x1 worlds with a test-only alliance catalog. First 100-client run passed functional checks but peak lag hit 5.637s. After scoping communication/service.py and live.py queries to skip unrelated alliance checks, the next run failed with HTTP 500 and PostgreSQL too many clients. Capped the shared SQLAlchemy pool in database.py at 8 + 2 per process. Eight replicas previously allowed up to 120 connections. The two final runs had no logged HTTP 500, pool exhaustion or PostgreSQL connection rejection.

| Clients | Mines | Verified sync and history pairs | Chat send / notification / history p95 ms | Peak DB connections sampled | Peak lag s |
| --- | --- | --- | --- | --- | --- |
| 50 | 40 | 320 | 71.4 / 217.4 / 285.1 | 62 | 2.163 |
| 100 | 90 | 720 | 238.6 / 276.0 / 449.1 | 77 | 4.696 |

Each final run verified 40 paid orders and their retries and refunds. At 100 clients buy p95 was 593.6ms, construction p95 1828.4ms. Ruff and mypy app (222 files) passed. `pytest -q tests/test_chat.py tests/test_chat_live.py tests/test_city.py tests/test_auth.py` passed 22 with the existing Starlette warning. Added channel visibility equivalence assertions. Stopped isolated stacks. No catalog rollout. Next stress physical deliveries and combat and repeat peak lag checks before capacity acceptance.

### M10 concurrent paid market reservations

Extended tests/test_capacity_probe.py with the shared paid setup from tests/test_market_api.py. Ran [the replica procedure](TESTING.md) twice with five worlds, 500 accounts and MIXED, MARKET and TRADE enabled. Only setup uses test clock advances. Ten traders are included in each active count. Each run completed 40 reservations, 40 exact retries and all cancellations, refunds and withdrawals with 40 payment debits. Per-city SQL verification after the 100-client run found 16 entries per participant, 24000 milli credits or 80000 milli steel debited and zero net change. The 50-client run checked these invariants in the probe.

| Clients | Traffic s | Mines | Buy / retry / refund p95 ms | City / ledger / map / market p95 ms | Peak lag s |
| --- | --- | --- | --- | --- | --- |
| 50 | 119.8 | 40/40 | 195.6 / 15.8 / 142.7 | 31.6 / 7.4 / 32.2 / 38.3 | 1.983 |
| 100 | 120.9 | 90/90 | 178.2 / 20.4 / 288.2 | 48.9 / 11.3 / 48.1 / 48.3 | 3.259 |

Ruff passed. `pytest -q tests/test_market_api.py` passed seven with the existing Starlette warning. Stopped both stacks. Next cover physical dispatch and delivery under load, combat and live chat. No full capacity acceptance.

### M10 construction reservation

SQLAlchemy before_cursor_execute counts on a warmed authenticated interception-1 starter coal mine POST fell from 71 to 57 statements. cities/service.py updates fixed-point stocks and construction demand on the settled state before economy/kernel.py replans. If work completed during settlement, reload derived effects. No change to world locking. Added a comparison against a full transactional reload in test_survival_commands.py.

Ruff and mypy app (222 files) passed. The nine economy, city, rail, research and market suites listed below passed 54 with the existing Starlette warning. Five-world replica probe with mixed and market reads, 100 clients, 76.4s, 100 builds completed. POST p95 2205.7 → 2038.0ms and locking lookup 1656.0 → 1458.8ms. Build p95 rose 191.9 → 201.6ms. One run cannot establish stable gains. Peak sampled lag 3.657s. City/ledger/map/market p95 47.9/11.9/62.7/60.8ms. Stopped the isolated stack. Next verify paid trade under sustained load and continue multiplayer acceptance.

### M10 economy work under the world lock

Reused the just-flushed state in economy/kernel.py when updating rail wakes at the same timestamp. Kept both ledger writes and the world lock. In economy/persistence.py validate the catalog ID computed by the checkpoint encoder once per save. Ruff and mypy app (222 files) passed. `pytest -q tests/test_{economy_persistence,survival_commands,city,rail_work,rail_disruption,rail_api,building_research,research_support_operations,market_api}.py` (expanded paths) passed 52 with the existing Starlette warning. A separate new test in test_rail_work.py passed, checking a single load, corrected due time and equality with a fresh session.

Repeated the five-world mixed market probe on eight replicas. All 100 constructions completed in 76.6s of traffic. POST p95 2205.7ms. World lookup, build, receipt and remaining p95 were 1656.0/191.9/10.7/490.5ms. The build phase fell slightly but the locking lookup rose, so no queue improvement established. City/ledger/map/market p95 46.0/10.4/51.4/55.2ms. Maximum sampled lag 4.136s. Stopped the isolated stack. Next profile SQL cost during settlement and verify sustained multiplayer workloads.

### M10 construction timing

Added opt-in timings to worlds/routes.py and compose.capacity.yaml. Ran the [replica procedure](TESTING.md) with five x1 worlds, 100 clients and mixed plus market reads. The probe passed with 100 completed builds in 76.6s of traffic. Peak sampled lag was 3.807s. The locking world lookup dominated at p95 1568.5ms versus 199.9ms for construction, 16.9ms for receipt and commit, and 552.8ms outside those phases. The lookup includes authorization and database round trip. Up to 57 lock waiters appeared in 4/137 positive samples. Next profile settlement under the lock before changing concurrency semantics.

Ruff and mypy app (222 files) passed. `pytest -q tests/test_city.py` passed 12 with the existing Starlette warning, including disabled timing and idempotent replay. Exported OpenAPI matched apps/web/openapi.json. Stopped the isolated stack.

### M10 market browsing and construction bursts, 2026-12-19

Ran the [replica procedure](TESTING.md) twice with five x1 worlds, 100 clients, mixed reads and `IRONWINTER_CAPACITY_MARKET=1`. Both runs completed 100 builds and 17,300 reads including 800 market views. The probe now times construction, round schedule slip and p99 separately. In cities/service.py construction reuses the settled research list before reserving resources, avoiding an extra economy reload under the world lock.

- Before and after construction p95 2567.2 → 2408.1ms, p99 2656.0 → 2511.7ms. City/ledger/map/market p95 34.4/7.5/39.9/37.0 → 47.0/10.8/58.3/64.6ms. Maximum sampled simulation lag 3.116 → 3.703s. Round start delay p99 2.2 → 5.9ms. One comparison cannot establish a stable speedup.
- Ruff and mypy app (222 files) passed. `pytest -q tests/test_city.py tests/test_survival_commands.py tests/test_building_research.py tests/test_research.py` passed 34 with the existing Starlette warning. Next measure world lock wait versus actual construction service time and exercise paid trade with operating trading posts. Live chat and combat under sustained load remain open.

### M10 five-world concurrency, 2026-12-19

Used the [network procedure](TESTING.md) on fresh isolated 0064 projects with five x1 worlds, 500 accounts and mixed traffic. Latencies below are city, ledger and map p95 in ms. Each client attempted one paid construction and 165 reads. The 15s HTTP timeout stayed unchanged.

- Baseline single CPU at 50 clients finished 50 builds in 136.3s of traffic, 1710.5/38.3/1574.3, peak lag 1.741s, API peak 103.31% CPU and 137.4 MiB. At 100 clients the initial POST burst timed out. Only 15 jobs were visible at inspection. The API logged SQLAlchemy pool exhaustion (5 + 10 connections). No valid read percentiles for that run.
- In database.py and main.py, queue before synchronous authentication and retain at most eight concurrent database permits per process through session cleanup. Keep the two-slot projection gate. City and economy code reuse scoped plots and avoid deep-copying the checkpoint before independent JSON decoding.
- Optional four-process API overlay, four CPUs and 2 GiB. Before changing the city lock, 100 clients finished 100 builds in 84.7s, 1517.3/27.5/1477.9, peak lag 4.070s. Lock waiters in 137/149 samples. API peak 352.84% and 464.9 MiB.
- Revisited read-only repeatable read in worlds/routes.py with both concurrency gates after the earlier unbounded snapshot regression. Legacy settlement still reauthorizes under a write transaction. At 50 clients on four CPUs, 50 builds finished in 77.7s, 240.3/28.0/227.2, peak lag 1.905s. Lock waiters in 6/137 samples. API peak 238.53% and 459.3 MiB. Hardware and application changes both contribute to the comparison with the single CPU baseline.
- Initial local pytest collection failed with stale FastAPI dependencies. Rebuilt the verification image. Final Ruff checks and mypy app (222 files) passed. `pytest -q tests/test_economy_persistence.py tests/test_city.py tests/test_survival_commands.py tests/test_map_intelligence.py tests/test_transit_sight.py tests/test_auth.py` passed 48 with the existing Starlette warning. Includes a 48-request authenticated burst, plot isolation and reading through an uncommitted world lock.

- At 100 clients with snapshots on four CPUs, 100 builds finished in 101.2s, 1561.9/31.6/1540.0, peak lag 2.987s. Lock waiters in 11/179 samples. API peak 314.89% and 459.4 MiB. Lock contention and lag improved, but throughput and tail latency regressed in this run. The exported OpenAPI SHA-256 matched apps/web/openapi.json.

- Eight Uvicorn processes sharing one listener (8 CPUs, 2 GiB) at 100 clients finished 100 builds in 79.8s, 1261.0/39.8/1240.3, peak lag 4.138s. API peak 502.37% and 865.5 MiB. Cumulative CPU time per process ranged from 4 to 150 seconds including setup.
- In infrastructure/Caddyfile and compose.capacity.replicas.yaml, opt into eight separately addressable replicas with least-connection routing. Each has a one CPU and 512 MiB limit (4 GiB total limit). Default single-upstream configuration passed Caddy validation. No main rollout. The following mixed runs used the replica profile.

| Clients | Builds | Traffic seconds | City / ledger / map p95 ms | Peak lag by world, seconds | Samples with lock waiters | Per-replica peak CPU range |
| --- | --- | --- | --- | --- | --- | --- |
| 50 | 50 | 75.6 | 36.4 / 8.5 / 31.8 | 2.259 / 1.709 / 2.541 / 2.154 / 2.057 | 3/135 | 28–35% |
| 100 | 100 | 78.1 | 61.5 / 14.5 / 64.5 | 3.852 / 3.359 / 3.653 / 4.263 / 3.931 | 7/134 | 51–61% |
| 100 repeat | 100 | 78.2 | 61.3 / 14.2 / 53.8 | 2.976 / 2.943 / 3.310 / 2.894 / 2.985 | 7/136 | 58–100% |

The repeat logged 2022/2013/2047/2027/2116/2021/2134/2120 successful reads per API instance. Maximum city/ledger/map latencies were 2203.3/1086.8/922.7ms despite passing p95 and sampled lag targets. Next investigate burst outliers and test sustained mixed gameplay including combat, trade and live chat. No single-CPU post-fix capacity claim or general production acceptance.

### Earlier measurements

- [TESTING.md](TESTING.md) documents the isolated capacity probe. Run against disposable data only. [OPERATIONS.md](OPERATIONS.md) covers backup and restore.
- One x1 world with 500 members and 20 active clients met both targets once (city p95 158.1ms, ledger 10.9ms, peak sampled lag 2.888s). Earlier trials exceeded 10s lag. The worker skipped up to eight consecutive visits under contention. The earlier snapshot experiment regressed and was reverted.
- The previous five-world database retained 100 members and four completed builds per world. Its ephemeral runner output was unavailable after Docker restarted. Latencies for that trial are unknown.
- The five-world mixed probe met both thresholds with bounded read concurrency. Repeat under broader gameplay traffic and check slower tail responses before release.

## Verification log

- M10 API concurrency. The FastAPI lifespan creates two shared city/map projection slots per process for the one-CPU API. Route dependencies wait before opening database transactions. Authentication, command handling and worker lock rules are preserved. ASGI clients without lifespan support bypass this limit. Ruff, mypy (222 files), OpenAPI comparison and 37 tests passed using `pytest -q tests/test_city.py tests/test_map_intelligence.py tests/test_transit_sight.py tests/test_auth.py tests/test_chat_live.py`. Existing Starlette test-client deprecation warning remains.
- Final mixed repeat with both optimizations. [Network procedure](TESTING.md) with `IRONWINTER_CAPACITY_WORLDS=5` and `IRONWINTER_CAPACITY_MIXED=1`, 500 memberships, 20 clients, 76.2s of traffic. All 20 paid builds completed, four per x1 world. City/ledger/map p95 were 254.5/25.9/338.2ms over 1500/1500/300 reads. Maxima were 1720.5/106.3/923.5ms. Maximum sampled simulation lag per world was 0.900/0.888/1.541/1.502/1.515s. Lock waiters occurred in 6/139 samples, peaking at 11. Peak CPU and MiB over 37 samples were API 99.09%/119.4, worker 15.38%/74.05, DB 29.98%/85.52, Redis 3.13%/3.90 and proxy 4.01%/18.69. Probe passed in 320.03s. This is one passing mixed run at 20 concurrent clients.

- M10 mixed network repeat after removing redundant catalog, plot and account work. Five x1 worlds, 500 accounts, 20 clients and 3,300 reads using the [network procedure](TESTING.md). All 20 builds finished. City, ledger and map p95 improved from 1221.3/422.4/712.0ms to 1047.1/342.4/539.1ms. Peak sampled lag was 5.509s, with two worlds over 5s. PostgreSQL had waiters in 146/146 samples, peaking at 11. API peaked at 102.11% CPU and 135.7MiB across 40 samples. The functional probe passed in 321.99s. Several release thresholds still failed.

- M10 API profiling on the retained synthetic five-world database. Twenty warmed direct handler calls under cProfile took 670 → 579ms for city, 574 → 372ms for map and 46 → 37ms for ledger. These are aggregate local timings. Map and transit sight now reuse the validated request catalog in map projection and NPC event lookup (one catalog load per map instead of three). Public world visibility skips a redundant account lookup. City projections reuse vacant plot quotes within one response and compute levels in one pass. Ruff and mypy passed. `pytest -q tests/test_city.py tests/test_survival_commands.py tests/test_map_intelligence.py tests/test_transit_sight.py` passed 36, then the expanded starter-city assertions passed separately.

- Archived the prior log byte-for-byte, verified by file hash. Keep this checkpoint concise. Record the command, outcome, relevant files, blockers and next action after each milestone.
- M10 mixed baseline in `tests/test_capacity_probe.py` using [the network procedure](TESTING.md) with five x1 worlds, 100 members and four active clients each. The 91.4s workload failed with 4/20 builds completed. All 20 completed after traffic stopped. Worker logs showed 149/150 visits skipped in the last 31s before completion. City, ledger and map p95 were 1208.5, 402.4 and 677.2ms. Worst sampled lag was 30.858s, with lock waiters in 163/165 samples. Peak CPU and MiB over 45 samples were API 103.43%/137.2, worker 16.55%/73.98, DB 37.97%/130.4, Redis 3.02%/7.4 and proxy 3.70%/19.32.
- `app/worker.py` now visits available worlds before rotating through up to two skipped worlds per page with a 500ms lock timeout per retry. Ruff and mypy (222 files) passed. The first outbox crash test ran with a competing worker and failed. After stopping that worker, `pytest -q tests/test_worker_health.py tests/test_outbox_recovery.py` passed 5, including a real held-lock timeout. The expanded two-poll rotation test passed separately. The existing Starlette test-client deprecation warning remains.
- M10 mixed repeat with bounded retries, same five-world procedure. All 20 paid builds completed during 95.5s of traffic, four per world. City, ledger and map p95 were 1221.3, 422.4 and 712.0ms. Peak sampled lags per world were 6.306, 5.195, 2.846, 10.084 and 5.142s. PostgreSQL had up to 11 waiters and lock waits in 170/171 samples. Peak CPU and MiB over 46 samples were API 101.31%/137.3, worker 21.03%/74.1, DB 31.97%/129.7, Redis 3.55%/4.81 and proxy 3.29%/19.09. Functional probe passed in 329.22s. City and map latency and four worlds' lag exceeded provisional gates. Next profile CPU and serialization on the saturated one-CPU API and retest repeatability.

## UI-01 · Standalone design system for owner review

See [implementation report](ui/ui-01-report.md) for reproduction, measurements, local screenshot paths and outstanding issues. Added apps/web/showcase.html, src/design-system, src/showcase, generated art metadata, separate Vite build mode, tools/ui01 and provenance records. Updated UI inventory, standard and roadmap. R14 generator and R17 command_center approved. Separate power_plant art pending.

pnpm test passed 15 tooling and 17 frontend cases. pnpm typecheck, pnpm build, pnpm --dir apps/web build:showcase and node tools/ui01/verify.mjs passed. Eight Edge/Firefox PL/EN browser cases. Production game output unchanged in size. Kit exceeds the 200 KiB target by 1,616.3 KiB. Art and screenshots remain local pending distribution rights. Stop for owner review before UI-02.

## UI-01.1 · Asset performance checkpoint

UI-01 visually approved. [Performance report](ui/ui-011-report.md) records browser comparisons, source sizes, cold and warm body bytes and proposed budgets. Updated tools/ui01 export, measurement, reporting and verification scripts, design-system image selection and local art manifests. All original inputs preserved. Initial artwork fell to 280,200 B at 1× and 358,960 B at 2×. Repeat artwork bodies were zero with HTTP validation. All 55 exports total 470,800 B. The 200 KiB target remains exceeded.

pnpm test passed 15 tooling and 17 web cases. pnpm typecheck, pnpm build, pnpm --dir apps/web build:showcase, node tools/ui01/report.mjs and node tools/ui01/verify.mjs passed. Eight UI-01 browser scenarios passed. Local images and captures remain excluded. Await owner approval before changing budgets or starting UI-02.

## UI-02 · Game Shell and Entry for review

Owner approved UI-01.1 Q90, immediate frost and 300/380 KiB initial artwork budgets. See [UI-02 report](ui/ui-02-report.md) for changed files, isolated setup, captures, coverage, rollback and limitations. The authenticated game uses the shared HUD, capability-aware rail, language and account controls. Entry, worlds and faction selection use the approved styling. Existing game screens and server contracts remain in place.

pnpm test passed 15 tooling and 17 web cases. pnpm typecheck, pnpm build, pnpm --dir apps/web build:showcase and an art-free build passed. node tools/ui01/verify.mjs passed eight cases. node tools/ui01/shell.mjs passed eight PL/EN journeys with real registration, joining, live balances, v31 and older worlds, GM checks, retry after a failed city read and no replay during navigation. Maximum tested cold shell artwork was 147,954 bytes, entry 209,752 bytes. The isolated stack was stopped. Vite warnings, preview socket resets and distribution clearance are documented. No deployment or UI-03. Await owner review.

## UI-03A · City rendering trial for owner review

UI-02 approved. The [trial report](ui/ui-03a-report.md) links the 12-anchor manifest, nine sprite families, clean terrain specification and 15 outstanding commissions. Added the private export and browser tools, geometry tests and an isolated city-trial build in apps/web. The study distinguishes temporary terrain and sample placement from the live read-only view. Normal build excludes trial code and artwork. No server, API or gameplay changes.

node tools/ui01/city-art.mjs exported 27 WebPs locally. pnpm test passed 18 tooling and 17 web tests. pnpm typecheck, pnpm build and pnpm --dir apps/web build:city-trial passed. node tools/ui01/city-trial.mjs passed five authenticated cases on two catalogs. node tools/ui01/shell.mjs passed all eight production shell cases. Fixed two overlapping central hit boxes and repeated checks. Stopped isolated stack. Keep artwork and screenshots local. Review scale, pivots and clean terrain before the full UI-03 migration.

## UI-03B.1 · Terrain validation for owner review

UI-03A approved. See [terrain report](ui/ui-03b1-report.md) for private source verification, isolated trial controls, per-plot alignment, browser evidence and limitations. Added tools/ui01/terrain.mjs and updated city-trial.mjs, trial view and CSS, registry and roadmap. Original PNG unchanged. All twelve painted centers sit approximately 24–40 logical pixels too high. Recommend correcting artwork only. No anchor, gameplay or functional city changes.

node tools/ui01/terrain.mjs exported private Q90 variants. pnpm test passed 18 tooling and 17 web cases. pnpm typecheck, pnpm build and pnpm --dir apps/web build:city-trial passed. node tools/ui01/city-trial.mjs passed five authenticated cases. City art measured 749,342 and 1,724,634 cold bytes with zero warm response body bytes. Ordinary build excludes trial assets. Stop for owner review.

## UI-03B.2 · Terrain v2 ready for owner review

[Report](ui/ui-03b2-report.md) recommends GO for the terrain only. Updated private terrain preparation, registry, trial layers and browser checks, terrain and sprite specifications, inventory and roadmap. V1 and procedural ground remain available. No changes to the anchors, gameplay, server, functional city or shell. Both PNG hashes and the regenerated asset registry were verified.

pnpm test passed 18 tooling and 17 frontend cases. Type checking, normal, showcase and trial builds passed. Browser checks passed 5 city, 8 shell and 8 showcase cases. Initial city artwork measured 691,256 and 1,629,912 bytes with zero warm artwork body bytes. The 2 MiB limit remains. Isolated stack stopped. Keep private captures local and await approval before migration.

## UI-03C · Twelve-building study

Terrain v2 approved. [Validation report and commands](ui/ui-03c-report.md) recommend GO for Warehouse, Power Plant and Guard Tower pending owner review. Updated the isolated trial, expansion mapping, sprite metadata, CSS, registry, exporter, browser and geometry tests, inventory, checklist, standard and roadmap. Anchors and gameplay unchanged.

Repeat export stable. 19 tooling, 17 web, 6 city, 8 shell and 8 showcase cases passed, as did type checking and production, trial and showcase builds. Cold image bodies were 782,736 / 1,839,446 bytes with zero warm bytes. Keep artwork and screenshots local pending rights clearance. Twelve identities still lack sprites. Await owner approval before proceeding.

## UI-03D · Complete sprite registry

All 24 designs are owner-approved. [QA report, commands and measurements](ui/ui-03d-report.md). The Pillow CLI and config, compatibility entry point, city trial, geometry, sprite and provenance manifests, browser checks, tests, inventory, delivery checklist, standard and roadmap now cover 24 IDs and 48 private WebPs. Group and individual exports reproduced hashes. Original generator smoke touches its source edge and is flagged. Preserve private inputs and local captures. No change to anchors, server, functional city or gameplay.

Ruff, 5 Python checks, 20 tooling and 17 web tests, typecheck, production, showcase and trial builds passed. Browser checks passed 7 city, 8 shell and 8 showcase cases. Cold trial artwork bodies were 711,590 and 1,582,202 bytes, warm zero. Await UI-03D owner review and rights clearance before release.

## UI-03E · Ground integration

UI-03D received visual and technical acceptance. Updated the isolated trial, ground canvases, path configuration, CSS, topology and browser checks, acceptance note and roadmap. [Report and local evidence](ui/ui-03e-report.md). The trial keeps all sprites, registration, server and production screens unchanged. No new artwork files.

Owner visual approval for UI-03E was recorded on 2026-12-23, including the road network, foundation snow blending, contact shadows and heating-ring overlays. `/design/` is now gitignored so private reference masters can be imported locally without entering version control. **UI-03F is closed** in the isolated city-trial renderer: access roads meet the painted foundations, the loop course and wear are less even, and selection follows the isometric foundation. **[Owner visual approval](ui/ui-03f-report.md) was recorded on 2026-12-23** for `10f0a85`, with its known limitations accepted. Production city migration is not authorized. STANDARD verification: 6 city-trial unit tests, typecheck, production and trial builds, 7 city-trial browser cases, all exit 0; cold trial artwork bodies unchanged at 711,590 and 1,582,202 bytes.

**UI-03G playable city** — **closed**, owner accepted visually and functionally **2026-12-24** on `codex/ui-01` (product **`ae15e39`**). Pass 4b + G.1 scope in [ui-03g-report](ui/ui-03g-report.md); accepted polish in [ui-polish-backlog](ui/ui-polish-backlog.md). No merge to `main` in this pass.

**UI-03G.1 label correction** — **closed** with UI-03G **2026-12-24**.

**UI-03H new city in real game** — **closed**, owner accepted **2026-12-25** (GO / ACCEPTED) on `codex/ui-01` (reviewed head **`3daee44`**): default modern view, classic fallback, art guard + manifest approval, diagnostics only in `city-trial` build. Test scope and results are in [ui-03h-report](ui/ui-03h-report.md); accepted MVP limitations are in [ui-polish-backlog](ui/ui-polish-backlog.md). No merge to `main` and no deployment; UI-04 not started.

**MERGE-01B.1 Docker build fix** on `codex/ui-01`, **2026-12-25**: `apps/web/Dockerfile` now copies `assets/manifest.json` before `pnpm build`, because the art guard reads it. `docker compose build web` fails before the change, and after it passes without the artwork pack (0 images) and with it (107 images); a modified image still stops the build. Follow-up infrastructure items are recorded, not started, in [INFRASTRUCTURE_BACKLOG](INFRASTRUCTURE_BACKLOG.md). No merge to `main`, no pull request and no deployment.

**MERGE-02B review fixes** on `codex/ui-01`, **2026-12-25**: shell Production and Season quests open the correct city panel on the first click from other pages (shell focus token for modern/classic); art guard scans bundled JS/CSS for static `data:` images (Rollup chunk `code`, full CSS including quoted `url("data:…")`; 2026-12-25 follow-ups tighten SVG and raster matching). Verified with `pnpm typecheck`, `pnpm test`, `apps/web` build with and without local artwork, and `node tools/ui01/city-nav-panels.mjs` (intercepted). PR [#5](https://github.com/lotoos0/ironwinter/pull/5) only; no merge and no deployment.

**UI-04B World Map Foundation** (2026-12-28) on codex/ui-04 from main 948b7b0 (PR #5). Centralized viewport bounds, zoom, raid/outpost centering and canvas CSS-coordinate picking. Selection stays at world coordinates across viewport changes. Placeholder tiles cannot authorize a dispatch. Scout, expedition and founding quotes must match the army and target. No server, asset or renderer layer changes. Local web validation passed (34 tests in 12 files, typecheck, production build with chunk size warning). Tests cover out-of-order queries, account/world separation, off-screen targets, mismatched quotes and static native picker rendering. Live browser gestures and WebGL failure recovery were not exercised. UI-04C awaits separate approval.

**UI-04C Layered World Map Renderer** (2026-12-28) on codex/ui-04 from d2db18a. Four persistent Pixi Graphics layers for terrain, objects, explored shading and selection. Visual comparison skips timestamp-only refreshes. Account/world keys isolate the canvas. Teardown destroys child contexts, including late initialization. Local web tests 42/42, typecheck and production build passed (chunk size warning).
Chrome 159 headless, local Vite, WebGL SwiftShader enabled, same 32x32 fixture with six terrains, resources, cities, camps, outposts and all visibility states. Five warmups then 20 React root selection updates per version. Median performance.now from root.render to return from Pixi render was 10.95 ms before and 0.20 ms after. Newly attached Graphics per selection fell from 1024 to zero. This excludes GPU presentation and live network gameplay. Canvas readback differed at 2406 of 589824 pixels by at most one channel level. Pointer tap and drag agreed. Separate WorldMap browser fixture verified cleanup across account/world changes and native selection after forced init failure. UI-04D awaits approval.

**UI-04D World Map Workspace** (2026-12-28) on codex/ui-04 from 51cff38. Desktop board and sticky field inspector, stacked at 1000px and below. Shared panel frame, primary actions, resource icons and mounted operation tabs with PL/EN empty states. Renderer, geometry and command contracts unchanged. Web tests 44/44, typecheck and production build passed (chunk size warning).
Chrome headless with the running Vite frontend, direct map entry and controlled API fixtures at 1672/1280/768/390px. No page overflow across operation tabs. Verified retained canvas and target, zoom, keyboard picker, click/tap, raid and outpost inspection, expedition preview, reward planning, home, loading/error/stale/catching_up, Canvas 2D and HTML fallback. No live server commands, physical device or multiplayer acceptance. Screenshots retained outside git. UI-04E awaits approval.

**UI-04E.1 Terrain asset preparation** (2026-12-30) on codex/ui-04 from e043806. Private source images frozen_plains and iron_mountains (1254 x 1254 PNG, AI-generated via OpenAI ChatGPT for IRONWINTER) were checked by SHA-256 and kept unchanged in the private archive. `tools/ui01/world-terrain.mjs` makes seamless 1024 x 1024 bases without resampling: a 1024 px period with the 230 px spare as overlap, joined along a closed minimum-error cut with a 6 px linear feather, first top-to-bottom and then left-to-right. It shifts each base to its target mean (#A9BCC9 plains, #4B5A66 mountains) and compresses plains highlights above a pixel mean of 205. It also draws the shared sheet of 16 corner masks (512 x 512, 120 px content with 4 px extrusion, white RGB, coverage in alpha, lossless). The output folder `apps/web/src/game/world-map/terrain/` is gitignored. The three files are registered as internal-review; no image is committed. The renderer, art guard and fallbacks are unchanged. UI-04E.2 awaits owner approval.

**UI-04E.2 Two-Biome Terrain Prototype** (2026-12-30) on codex/ui-04 from 32b7bc1. Integrated `frozen_plains` and `iron_mountains` base textures and the shared 16-frame corner mask sheet into the UI-04C PixiJS layered renderer (`terrainLogic.ts`, `terrainBaker.ts`, `mapLayers.ts`, `MapCanvas.tsx`). Terrain bakes into a persistent RenderTexture anchored to world coordinates (8-tile modulo) using Pixi's built-in `erase` blend mode with inverted-alpha 120 px mask frames (preserving 4 px extrusion) and WebGL-only baking; Canvas 2D and missing/partial packs fall back to flat colours and symbols. The other four biomes keep their flat colours and symbols; markers gain light outlines on dark terrain tones and dark outlines on light terrain tones; selection keeps its dark and light outline. Unknown/missing neighbours never expose hidden data and unknown tiles remain opaque `#111B23`. Web tests 54/54, typecheck, art-guard tests and production build without terrain art passed; production build with internal-review terrain art fails as intended. Browser verification ran in headless Chrome 157 (WebGL SwiftShader) against the real local API (PostgreSQL 17, Redis 8) with account explorer8 in Explored Winter, plus player and second for account and world changes, at 1672/1280/768/390 px and 8x8/16x16/32x32 views. Selection changes and unchanged 15 s refreshes did not rebuild terrain; a scout that changed visibility did. Partial packs without the mask sheet had painted non-matching tiles white because PixiJS ignores a Graphics blendMode outside a render group; square cut-outs now use sprites. Masks alone keep the UI-04C drawing, and render targets are allocated only after a biome texture loads. Marker outline contrast measured from real pixels at 8x8 and 16x16 is 6.84-9.75:1 on visible plains, 4.43-7.88:1 on visible mountains, 2.66-3.43:1 on fogged plains and 2.56-3.28:1 on fogged mountains. Some fogged plains, mountain, lake and thermal-valley markers remain below 3:1; the UI-04C layer order is unchanged. Recorded POL-W02 and extended POL-W01. Guard, manifest and server unchanged. Owner visual acceptance pending.

**UI-04E.2a Marker Visibility Correction** (2026-12-30) on codex/ui-04 from 47705e1. Added a `history` layer between fog and selection for markers of explored tiles, drawn only from each tile's stored historical intel. Visible markers remain in `objects` below the fog; unknown tiles draw no markers. Historical markers keep their shapes and use hollow light outlines chosen against the fogged terrain tone; historical ruins have a muted fill and a diagonal stroke. Fog colour and alpha, visible marker styles, selection styles, terrain baking and the backend are unchanged. The PL/EN legend explains historical markers; inspector labels for stale contacts are unchanged. Web tests 63/63, typecheck and production build without private terrain art passed. Headless Chrome against the real local API measured 55 matching marker samples before and after at 8x8 and 16x16: the lowest explored contrast rose from 1.78:1 to 4.31:1, and all 55 samples were at least 3:1 afterwards. Selection passed on visible and explored snow, mountains and flat lakes without changes. Browser checks covered inspector labels, keyboard selection, tap and drag, the 15 s refresh, world changes, texture cleanup, missing terrain art and the Canvas fallback. Outposts, ruins and historical cities were checked only with unit tests and a synthetic fixture. Owner visual acceptance pending.
