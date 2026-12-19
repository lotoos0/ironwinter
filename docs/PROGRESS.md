# IRONWINTER implementation status

## Resume here

IRONWINTER 1.0 is multiplayer-only. Retain lone-player PvE on multiplayer servers, independent x1/x5/x10 clocks and isolated audited development controls. Solo and full AI civilizations are in [POST_RELEASE.md](POST_RELEASE.md). See [ROADMAP.md](ROADMAP.md) and [DEFINITION_OF_DONE.md](DEFINITION_OF_DONE.md) for all gates.

The [complete historical log through c7c3a8a](PROGRESS_ARCHIVE.md) preserves commands, failures, fixes and earlier acceptance evidence. Search by milestone, file or feature when needed. Historical in-progress handles and old rollout instructions are records of past sessions. Verify current Git state, test processes, schema and world bindings before relying on them.

## Release status

| Stage | Verified progress | Open work |
| --- | --- | --- |
| M0–M5 | Local acceptance through civic-progression-1 | Release-wide balance, regression and browser coverage |
| M6–M7 | Trade, transport, combat, interception, development support/escort, alliance systems, chat and moderation | Integrated catalog and operator activation, broader multiplayer combinations and browser acceptance |
| M8 | Seeded GM scenarios, manual clocks, grant isolation, lone-player paid PvE across four factions and three speeds | Full GM and multiplayer acceptance |
| M9 | Development seasons, quests, objectives, standings, archives, medals and successor API scenarios | Browser journeys, balance and release activation |
| M10 | Worker monitoring, crash drills, restore, runtime dependency audits and load probes | Repeatable capacity, full E2E, security, accessibility, assets and operational release gates |

The last documented main rollout was 0039 with 33 worlds. Isolated verification reached 0064. Preserve catalog bindings and defaults. Public deployment requires separate authorization.

## Current work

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
