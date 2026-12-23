# Verification and release gates

## GitHub Actions CI

`.github/workflows/ci.yml` classifies each push and pull request from the diff
against the nearest ancestor with a completed successful `push` run of this
workflow in this repository. Documentation-only changes (`docs/**` and root
Markdown) run the `changes` job: UTF-8 and merge-conflict checks on changed
Markdown. Frontend-only changes also run `web` (typecheck, test, build).
Backend, shared contracts, dependencies, infrastructure, workflow files and any
unknown path run full CI. Full CI runs `backend-static` (OpenAPI export and
generated-client diff, ruff, mypy), six `backend` shard jobs, and
`backend-coverage`. Jobs `backend-1` through `backend-6` each have their own
PostgreSQL 17.4 and Redis 7.4.3, migrate with Alembic, run assigned tests with
`pytest -q --durations=30`, then run `alembic check`. `main`, `release/**` and
tags always run full CI. If the baseline cannot be determined, CI is full. A
later documentation commit does not skip validation left unproven by a cancelled
or failed run.

Working branches and pull requests cancel superseded runs of the same workflow,
event and ref. `main`, release branches and tags use a unique concurrency group
per run. The `foundation` job always runs and succeeds only when `changes`
succeeded and the jobs required by the chosen scope finished as expected. Full
scope requires `web`, `backend-static`, every backend shard and
`backend-coverage` to succeed. Documentation and frontend scopes skip every
backend job.

### Parallel backend shards

`tools/pytest-shard.mjs` collects the suite, reads `tools/pytest-times.json` and
assigns each test to exactly one of six shards. Files stay together unless a
file is heavier than one shard's target load. Tests inside a shard keep
collection order. A test with no recorded time uses the median recorded time
and still lands in one shard. The planner does not hardcode the collected
count.

Each shard writes a pytest JUnit XML report. `backend-coverage` collects the
suite again and checks that the six reports contain every collected test exactly
once. A missing shard report, a duplicated test in one shard or across shards, a
missing test or an unknown test fails the job.

Refresh times after a full run by downloading the `backend-shard-*` artifacts
into one directory and running:

```sh
node tools/pytest-shard.mjs times --reports shard-reports --out tools/pytest-times.json
```

Run one shard locally from the repository root against a migrated test database:

```sh
cd apps/server && uv run pytest --collect-only -q --disable-warnings > ../../collected.txt
cd ../..
node tools/pytest-shard.mjs plan --collected collected.txt --out pytest-shard-plan.json
node tools/pytest-shard.mjs run --plan pytest-shard-plan.json --shard 1
```

## M6–M9 local feature regression

Run inside the isolated Compose test service with the test database migrated.
Keep the public-mode seed and clock fixtures confined to that database.

```sh
pytest -q tests/test_market_escrow.py \
  tests/test_market_shipments.py \
  tests/test_market_dispatch.py \
  tests/test_interception_worker_race.py \
  tests/test_chat.py \
  tests/test_chat_live.py \
  tests/test_alliance_api.py \
  tests/test_protection_persistence.py \
  tests/test_scenario_seed.py \
  tests/test_outbox_recovery.py \
  tests/test_multiplayer_season.py \
  tests/test_season_api.py \
  tests/test_season_clock.py \
  tests/test_scenario_pve.py::test_paid_construction_recruitment_and_expedition_unlock_quest_claims --tb=short
pytest -q tests/test_friendly_supply_api.py \
  tests/test_field_supply_boundaries.py \
  tests/test_interception_policy.py \
  tests/test_interception_api.py \
  tests/test_interception_combat.py \
  tests/test_rail_shipments.py \
  tests/test_air_intercity.py \
  tests/test_relations_api.py \
  tests/test_worker_health.py --tb=short
pytest -q tests/test_factions.py --tb=short
pytest -q tests/test_season_competition.py::test_active_leagues_across_all_phases \
  tests/test_season_api.py::test_season_configuration_is_audited_isolated_and_follows_world_time --tb=short
```

The active league cases use remembered contact for invitations. The matched
combat sample uses the deterministic battle engine. These checks complement
the paid combat and browser runs documented in PROGRESS.md.

## Combined season and convoy checks

Run on an isolated migrated stack with a worker, using a local bootstrap
operator. In the Polish GM panel select the alliance development rules and
switch to public. Verify that both development choices disappear and the
default returns. Switch back, select v30 again and create a 90-day manual
world. Join and advance by 7776000 simulation seconds. Wait for the worker
to finish archiving before confirming rollover in English. Join a different
city on the successor and check Awakening. Repeat the advance and confirm
rollover in Polish. Check the two archived cities separately from the fresh
third city. At 390 and 1280 pixels verify the final ranking label, city and
alliance scopes and the successor notice. The live ranking must not reuse
an archived table or an earlier world's rows.

Run these cases from the test container against the isolated test database.

```sh
pytest -q tests/test_season_api.py tests/test_chat.py tests/test_alliance_treasury.py
pytest -q tests/test_escort_paid_combat.py::test_development_alliance_preview_paid_interception
```

The seasonal API test uses two operators and remembered contact. The convoy
cases use three development participants, a fixed seed and controlled time.
Do not treat these as public admission tests or real-time load benchmarks.

The [operations guide](OPERATIONS.md) covers candidate builds, backup and restore, upgrades and monitoring.

Unit: economy conservation, boundaries, storage, workforce, heat, weather, independent clocks, fixed x1/x5/x10 and administrator-only development acceleration, combat determinism/casualty bounds, pathfinding, research DAG, score, loot. Integration against real PostgreSQL/Redis: migrations, simultaneous spending, duplicate idempotency keys, worker crash/restart, outbox, escrow partial delivery/loss, capture, protection, world isolation, fog filtering, NPC event legality, audited administrator scenario controls, player rejection of world creation/time/resource controls, development/production isolation and season finalization. Property tests: no negative balances, no duplicated units/items, conserved transfers, same seed/snapshot/version gives same result. E2E Playwright: registration → world → upgrade → research → recruit → scout → battle → outpost → trade → alliance → season result; two independent accounts; complete lone-player PvE progression/season on a multiplayer server; PL/EN and mobile; admin moderation/development scenarios. Solo UI, player pause/speed and full civilization AI are excluded from 1.0 gates (POST_RELEASE.md). Use audited administrator-controlled accelerated test clocks/scenarios, not player controls or real multi-day waits. Test resource generation is ledgered and forbidden in production worlds. Verify browser console and network errors, accessibility and no dead controls. CI lint/type/unit/integration/build/E2E; report exact commands/results. Load test 500 simulated memberships with documented concurrent users and workload, measure p95 API latency, event lag, DB contention, CPU/RAM; provisional targets p95 <500ms ordinary reads and <5s event lag at normal load; revise only with evidence. Backup/restore and crash recovery drill. Release only when DEFINITION_OF_DONE.md and all preserved approved features work, no critical/high unresolved security defects, all required tests pass, capacity claims measured, assets licensed, complete season tested and deployment docs reproducible.


M4 milestone evidence: see M4_ACCEPTANCE.md and balance/M4-common-progression.json. The twelve common-unit progression cases cover four faction IDs at x1/x5/x10 using actual construction/recruitment and physical PvE/outpost operations, plus separate real depot/automaton and competing two-account founding cases. Run `docker compose run --rm test sh -c '.venv/bin/pytest tests/test_m4_progression.py tests/test_outpost_founding.py -q'` for the focused acceptance suite. To reproduce the measured twelve-case JSON, capture `pytest tests/test_m4_progression.py -q -s -x -k common_unit` stdout and pass it to tools/m4_progression_report.py. The schedule is not an optimal build order, every offline policy, full faction parity or a load test; all broader release requirements above remain active.

Readiness regression: docker compose run --rm test .venv/bin/pytest -q tests/test_readiness.py tests/test_auth.py covers actual rollback-only PostgreSQL revision mismatches/missing version table, generic503, liveness independence, recovery after rollback and existing auth.9cases pass. Never edit main alembic_version to exercise health faults; the fixture uses an isolated test session/transaction and restores all state.
M10 TestDB 0064 restore rehearsal. pg_dump -Fc produced a 264558408-byte archive and pg_restore --exit-on-error restored it into a separate empty database. Compare alembic_version, sorted world/catalog bindings and canonical JSON fingerprints for world_seasons, final_standings, season_medals and quest_claims. The rehearsal matched 9077 worlds, 32 schedules, 12 archives, 7 medals and 18 quest claims. The restored database passed alembic check and API readiness. A separate empty database passed alembic upgrade head, check and readiness. Use isolated databases and remove rehearsal copies after verification.

M10 single-world capacity probe. Create a disposable database with `docker compose exec -T db createdb -U ironwinter ironwinter_capacity`. Apply migrations and run the probe with the command below.

```sh
docker compose --profile test run --rm -T --name ironwinter-capacity -e IRONWINTER_CAPACITY_PROBE=1 test sh -c 'export DATABASE_URL=${DATABASE_URL%/*}/ironwinter_capacity; .venv/bin/alembic upgrade head && .venv/bin/pytest -q -s tests/test_capacity_probe.py'
```

Record CPU and RAM during the workload with `docker stats ironwinter-capacity ironwinter-db-1 ironwinter-redis-1`. The probe uses real registration, login and city setup for 500 accounts in one x1 world with the Interception catalog. Twenty clients each start one paid mine and then request their city and ledger once per second. The ASGI variant calls the native worker and outbox for this world. Both variants sample scheduled-event lag and PostgreSQL lock waiters.

The network variant uses a separate Compose project and database volume with no host ports. The same probe requests the API through Caddy over the container network while the normal worker runs independently.

```sh
docker compose -f compose.yaml -f infrastructure/compose.capacity.yaml up -d --wait --build web worker
docker compose -f compose.yaml -f infrastructure/compose.capacity.yaml --profile test run --rm --build -T --name ironwinter-network-probe test .venv/bin/pytest -q -s tests/test_capacity_probe.py
```

During the workload, record CPU and RAM for the probe, API, worker, proxy, PostgreSQL and Redis containers. Stop this stack with `docker compose -f compose.yaml -f infrastructure/compose.capacity.yaml down`. The command retains its test database volume. Representative gameplay and multi-world traffic remain part of the release capacity gate.

The network profile enables worker timing logs. Read them with `docker compose -f compose.yaml -f infrastructure/compose.capacity.yaml logs --timestamps worker`. Scan timings include session cleanup, chat retention and world discovery. World timings include attempting the row lock and, if acquired, settling and committing that world. An unacquired world takes no simulation step. Compare the timestamps with the workload window and lag samples before attributing delays to either stage.

For five worlds, pass `-e IRONWINTER_CAPACITY_WORLDS=5 -e IRONWINTER_CAPACITY_MIXED=1 -e IRONWINTER_CAPACITY_CLIENTS=50` before the test service name. Choose 20 (default), 50 or 100 total active clients. Each world has 100 members, including 4, 10 or 20 active players respectively. Each player starts one paid build, then attempts 75 rounds at one-second intervals with sequential city and ledger reads plus a map every fifth round. Slow clients fall behind. Compare elapsed time as well as p95, per-world completions and sampled lag. Omit all three variables for the original single-world workload.

Use a fresh Compose project name (`-p`) per run on every command. Save the summary and stop the stack before starting the next measurement. For the four-process comparison append `-f infrastructure/compose.capacity.multicore.yaml` after the capacity file on every command. This gives the API four CPUs and 2 GiB instead of one CPU and 512 MiB. Uvicorn starts four processes, each with its own projection semaphore and database pool. Check PostgreSQL connection headroom before increasing process counts.

Add `-e IRONWINTER_CAPACITY_MARKET=1` before the test service to browse the market on rounds 4, 14, …, 74. At 100 clients this adds 800 authenticated reads. New cities have no trading post, so this measures browsing only. The probe reports p95, p99 and maximum latency separately for the initial construction burst and each read path. Round start delay measures how far each client falls behind its one-second schedule after its construction response.

For the eight-process experiment set `IRONWINTER_CAPACITY_CPUS=8` in the Compose shell before starting the multicore project. This raises the CPU limit and Uvicorn process count together, retaining the 2 GiB memory cap. Eight processes admit up to 64 simultaneous database-backed HTTP requests. This is a local benchmark profile, not a production sizing recommendation.

For eight independently addressable instances, replace the multicore overlay with `infrastructure/compose.capacity.replicas.yaml`. Each replica inherits the one CPU and 512 MiB limits. Caddy selects the least busy upstream from the Docker DNS records for `api`. Start all eight before the probe and keep the replica count fixed during measurement. Verify all instances receive requests in the API logs. No command retries are added. Example for 100 active clients in a fresh project (change both project name and client count for 50):

```sh
docker compose -p ironwinter-bench100 -f compose.yaml -f infrastructure/compose.capacity.yaml -f infrastructure/compose.capacity.replicas.yaml up -d --wait --build web worker
docker compose -p ironwinter-bench100 -f compose.yaml -f infrastructure/compose.capacity.yaml -f infrastructure/compose.capacity.replicas.yaml --profile test run --rm --build -T -e IRONWINTER_CAPACITY_WORLDS=5 -e IRONWINTER_CAPACITY_MIXED=1 -e IRONWINTER_CAPACITY_CLIENTS=100 test .venv/bin/pytest -q -s tests/test_capacity_probe.py
docker compose -p ironwinter-bench100 -f compose.yaml -f infrastructure/compose.capacity.yaml -f infrastructure/compose.capacity.replicas.yaml down
```

The capacity overlay enables `IRONWINTER_CONSTRUCTION_TIMING=1` on API instances. Fresh construction responses expose three durations via Server-Timing. World includes the locking query and visibility check. Build includes settlement, validation and reservation. Receipt includes receipt persistence and commit. Outside phases is the remaining client elapsed time including network, admission, authentication and account locking. Percentiles are independent and cannot be summed. Replays omit these metrics.

For concurrent paid reservations add `-e IRONWINTER_CAPACITY_MARKET=1 -e IRONWINTER_CAPACITY_TRADE=1` to the mixed network example. Use a fresh disposable database. Two active players per world pay for generators, command centers and trading posts through HTTP. The test clock fixture advances construction during setup and resumes real x1 time before measurement. Each pair runs eight cycles at 15-second intervals starting at second five. Each cycle lists steel, reserves a partial purchase, replays the purchase key, cancels, claims the refund and closes the offer. Check one order and one payment debit per cycle and exact per-city net and gross ledger amounts. Remaining active players build coal mines and poll for 120 rounds. The run exercises escrow and refunds before dispatch. Physical deliveries need separate coverage.

Add `-e IRONWINTER_CAPACITY_CHAT=1` to the trade run for global chat. Creation alone uses an in-process operator with the unselectable alliance catalog fixture. Each builder opens one authenticated WebSocket through the proxy. Sellers send one message per cycle. Every subscriber checks the sync sequence and the exact world-specific REST history. Notification and history timings start before the send request and end at frame receipt and history response respectively. Neither measures browser rendering. Inspect API and database logs for HTTP 500 and connection errors alongside sampled connection peaks. Each API process shares eight pooled connections and two overflow slots across HTTP and WebSocket traffic. Reserve additional connections for workers and monitoring.

Add `-e IRONWINTER_CAPACITY_CONVOY=1` to the chat run to stage one paid delivery per world. Seed 46 fixes the scenario. Sellers build industry, recruit and transfer a supply crawler, quote the trip and dispatch before measurement. The test clock advances to about 45 game seconds before scheduled arrival and drains due events before joining the other cities. At x1 the buyer must see transit in cycle one and exact settlement by cycle five. Verify the seller collects the payment only once and each city's ledger includes the quoted provisions, steel and credit transfers alongside the eight cancellation cycles. This measures arrival and collection under load. Dispatch and the full return trip are outside the measured interval.

Add `-e IRONWINTER_CAPACITY_RETURN=1` to the convoy run to measure the homecoming instead. Advance setup through delivery to about 45 seconds before the planned final step. At x1 check the deployed carrier and collect payment in cycle one, then verify the exact completion time, final home tile, original owner's stationed crawler, empty cargo and zero additional payout in cycle five. Both variants run the native mission queue throughout. The measured windows cover separate parts of the trip.

Use `-e IRONWINTER_CAPACITY_DISPATCH=1` with the convoy run and omit RETURN to measure simultaneous launches. Setup stops at a paid order and a quote. On cycle three a shared barrier releases four requests per world for the same carrier and order, two copies each of two different command keys. Verify one committed receipt, an identical replay, two expected 409 responses with no receipt for the losing key, one loaded mission and one set of supply debits per world. The buyer must see transit without the mission ID. Each timing group has ten samples across five worlds, so nearest-rank p95 is the maximum.

## Public multiplayer v31

### Full season competition and recovery

In the isolated server test container run

```sh
pytest -q tests/test_season_competition.py tests/test_final_winter.py tests/test_strategic_objective.py
pytest -q tests/test_season_api.py tests/test_season_clock.py tests/test_multiplayer_season.py
```

The competition suite uses ordinary accounts on public-mode test worlds.
Only the fixture sets the seed and simulation clock. It advances the real worker
until all city checkpoints reach each whole-hour sample or the final archive
commits. The two invitations use remembered contact fixtures. No player obtains
GM clock, unit or inventory privileges. The strategic deposit and raid scenarios
use seeded manual development worlds and actual paid orders.

The recovery matrix rotates the four factions through the same four spawn
locations. Compare food in thousandths within each location, keeping the seed,
phase, worker priorities, construction sequence and elapsed game time fixed.
The competition matrix pairs distinct seeds, speeds and durations. Do not
interpret differences between those worlds as isolated effects of speed.

Use the isolated Compose test database for `pytest -q tests/test_multiplayer_season.py tests/test_season_api.py`. The public test advances elapsed time in the database, never through an administrator endpoint. The operator CLI test also uses fresh processes. For the repeatable four-faction opening run `pytest -q tests/test_scenario_pve.py::test_multiplayer_season_expedition_score_and_quests`. See BALANCING.md for targets.

In a local browser create an explicit public multiplayer-1 world as GM. Confirm seed and manual clock inputs are absent, join and verify that development operations are unavailable. Sign out and register a different ordinary account. Confirm that it can join, read the shared city ranking and form an alliance, with no operator navigation. Keep production credentials and data out of this check.
