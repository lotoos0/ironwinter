# Implementation status
## Status — 2026-11-26

IRONWINTER 1.0 is not complete. M0 foundation and M1 playable multiplayer city acceptance passed locally. M2 survival is in progress: deterministic engine/catalog/weather tests exist, but persistence, commands, worker integration and UI are not complete. M3–M10 are not implemented. The owner's multiplayer-first scope is binding; Solo/full civilization AI is deferred to v1.1+. No public deployment or push performed. Local commits: c2ac469 (M0), c48b083 (scope amendment/backend), 9e41fa4 (verified M1).

## M0 — Foundation (verified locally)

Acceptance: reproducible locked installs and builds; empty PostgreSQL migration; readiness checks PostgreSQL/schema/Redis; working registration/login/session/logout UI; hashed credentials and tokens; cross-origin/CSRF rejection; session rotation/expiry/revocation; PL/EN; responsive browser inspection; CI definition with equivalent local checks.

Implemented:
- React/TypeScript/Vite bilingual command-access UI with real API calls, explicit unfinished-world state, keyboard focus, status/error states, and original CSS artwork.
- FastAPI, SQLAlchemy, Alembic initial account/session migration, Argon2id, opaque revocable sessions, Redis account throttling, strict command Origin and logout CSRF, liveness/readiness.
- Non-root API/worker/proxy images, locked pnpm/uv dependencies, migration-before-start dependencies, internal PostgreSQL/Redis, loopback-only proxy, resource limits and graceful worker shutdown.
- Isolated verification image/test database and GitHub Actions workflow. Background worker currently removes expired sessions; durable gameplay event execution belongs to M1.

Commands and actual results:
- Read MASTER_PROMPT.md, AGENTS.md and every docs specification before implementation; initial `git status --porcelain` clean.
- `pnpm install` through approved network access: passed; generated pnpm-lock.yaml. `uv sync --project apps/server` with explicit standalone Python 3.12.10: passed; generated uv.lock.
- `node node_modules/typescript/bin/tsc --noEmit` in apps/web: passed after correcting DOM.Iterable configuration. `node node_modules/vite/bin/vite.js build`: passed, 48 modules, main bundle 242.12 kB (76.27 kB gzip).
- `node --test tools/*.test.mjs`: 1 passed (PL/EN key/nonempty-value parity).
- `.venv/Scripts/python.exe -m mypy app`: success, no issues; final verification image `.venv/bin/mypy app`: success across 5 source files.
- `.venv/bin/ruff check app tests migrations` in verification image: all checks passed.
- `docker compose config --quiet`: passed. `docker compose up -d --build`: passed after fixing host node_modules contamination with .dockerignore. API/database/Redis healthy; web and worker running.
- `docker compose exec -T db createdb -U ironwinter ironwinter_test`: passed. `docker compose build test`: passed.
- `docker compose run --rm test .venv/bin/alembic upgrade head`: passed on empty test database.
- `docker compose run --rm test .venv/bin/pytest -q`: 3 passed in 2.55s; one upstream Starlette/AnyIO deprecation warning, no hidden failures.
- `docker compose run --rm test .venv/bin/alembic check`: no new upgrade operations on populated test DB.
- Playwright CLI browser pass: Polish registration → login → English switch → 390×844 layout → reload retains login/language → logout → 1440×1000 layout. Visually inspected output/playwright/m0-mobile.png and m0-desktop.png. Console after reload/logout: zero errors/warnings. Initial anonymous session probe produced expected HTTP 401; no unexpected network failures.
- CI workflow is authored, not remotely executed. No release, load, balance, backup/restore or later-milestone tests are claimed.

Changed files: .gitignore, .dockerignore, .env.example, compose.yaml, package.json, pnpm-workspace.yaml, pnpm-lock.yaml, .github/workflows/ci.yml, README.md; apps/server/{Dockerfile,.dockerignore,pyproject.toml,uv.lock,alembic.ini,app/{__init__,database,models,main,worker}.py,migrations/env.py,migrations/versions/0001_accounts.py,tests/test_auth.py}; apps/web/{Dockerfile,package.json,tsconfig.json,vite.config.ts,index.html,src/{main.tsx,style.css,locales.json}}; infrastructure/Caddyfile, tools/locales.test.mjs, assets/manifest.json, docs/DECISIONS.md and this log.

Environment issues resolved: Docker initially stopped; started locally. Windows Store Python could not execute in sandbox; standalone Python downloaded into ignored .tools. Registry DNS unavailable in sandbox; approved network commands installed dependencies. Browser extension connector timed out; Playwright CLI verified the application without a token.

Known limitations/next steps:
- M0 auth is intentionally a foundation: SMTP verification/reset, IP-wide auth limits, deletion/privacy and full account lifecycle remain required before public release. No admin/public-world creation interface exists.
- Proceed with M1 under the approved revised scope: immutable starter catalog, administrator-created multiplayer/development worlds, player join, world-scoped city/plots/balances/ledger, fixed-point game clock, transactional idempotent upgrades, durable jobs/worker, real city/GM UI, concurrent spending and restart tests.
- Preserve approved decisions; do not claim 1.0 until all M10 release gates execute successfully.

## Approved scope change — Multiplayer First — 2026-11-26

Owner instruction applied without restarting/discarding M0. The previous goal turn delivered verified foundation work (progress). This turn inspected the clean M0 checkout plus current M1 drafts and the live local Compose services before reconciling scope.

Documentation:
- Updated MASTER_PROMPT.md, AGENTS.md, CLAUDE.md, README.md and docs/{DECISIONS,ROADMAP,GAME_DESIGN,GAME_MECHANICS,ARCHITECTURE,API,DATABASE,SECURITY,BALANCING,TESTING,UI_UX,PROGRESS}.md.
- Added docs/POST_RELEASE.md (Solo/full civilization AI, v1.1+) and docs/DEFINITION_OF_DONE.md (complete multiplayer-first 1.0 gates).
- Preserved the original decision record as explicitly historical/amended; only I.6/III.6/V.3 Solo portions are superseded. NPC/PvE, lone-player play on a multiplayer server, server-configured x1/x5/x10, independent deterministic clocks, full multiplayer systems and GM functionality remain required.
- Replaced former M8 Solo with multiplayer/PvE hardening and GM scenarios. M9/M10 depend on those gates, not Solo/AI.

Code review and reconciliation:
- M0 had no Solo controls or AI code. M1 drafts briefly had player-created private worlds; removed the player creation endpoint and owner-play semantics before any M1 release.
- Accounts now carry a default-false administrator role. World creation requires that role in both HTTP and application service paths. Public servers have fixed creation-time x1/x5/x10 speed. Development worlds are administrator-only.
- Added explicit audited host CLI for initial operator role/world creation, administrator-only development time acceleration and ledgered resource generation, audit reads, CSRF/rate/idempotency checks and rejection in production worlds. Full GM scenario templates/panel are still pending; not claimed complete.
- Added forward migration 0003, preserving accounts and prior M1 draft gameplay data by converting private draft test worlds to development worlds. No database reset/deletion. Initial M1 migration remains unchanged after execution in the test database. Internal clock anchors/paused state remain reusable engine data; no player pause/speed endpoints or Solo UI exist.
- Preserved reusable catalog snapshots, city construction/cancellation, ledger, world scoping, exact integer clock, command receipts, durable PostgreSQL job/event processing, restart catch-up and scoped outbox publication. No full civilization AI/controller/framework added.

M1 backend work present (not a completed milestone):
- New app/{worlds,cities,simulation,admin} models/services/routes, shared security/content services, starter game-data catalog, migrations, worker/outbox, OpenAPI export and generated frontend API types. Existing M0 browser UI remains until city/server/GM components are connected.
- World locks serialize mutations, account command locks serialize receipt creation. Reviewed lock order and changed account locks to PostgreSQL NO KEY UPDATE so worker outbox foreign-key checks cannot invert account→world order; regression coverage added.
- Verification service now builds from the repository root to include versioned game-data and mounts current source/tests/migrations read-only for local iteration.

Verification executed:
- Before scope reconciliation: M1 migration on populated M0 test DB, 9 backend tests passed, and Alembic reported no schema drift. These tests included draft private-world semantics and are superseded by revised acceptance below.
- After scope reconciliation: `docker compose run --rm test .venv/bin/alembic upgrade head` passed (forward migration on populated test DB); `.venv/bin/pytest -q` passed 10 tests in 9.91s; `.venv/bin/alembic check` reported no new upgrade operations; Ruff passed; mypy passed across 20 source files. One upstream Starlette/AnyIO deprecation warning remains.
- Revised tests cover administrator-only world/time/resource access, no player creation/pause/speed endpoints, development invisibility and production rejection, audit/idempotent grants/advances, shared-server two-account city/job isolation, FK world isolation, simultaneous spending, duplicate receipts, refund conservation, crash rollback/fresh-process completion/retry, exact clocks and catalog DAG validation.
- Exported current OpenAPI and regenerated schema.d.ts. Frontend TypeScript and Vite build passed (existing M0 UI; 48 modules). Added CI regeneration/diff gate; remote CI has not run.
- Final suite including the worker/outbox lock-order regression: `docker compose run --rm test .venv/bin/pytest -q` passed 11 tests in 10.48s; Ruff passed; mypy passed across 20 source files. `node --test tools/*.test.mjs`: 1 passed. `git diff --check`: passed (only Windows line-ending conversion notices).
- `docker compose up -d --build`: passed after scope reconciliation; API/PostgreSQL/Redis healthy and worker/proxy running. Live local schema is 0003; SQL inspection confirmed the disposable M0 browser account was retained. Browser reload shows online English M0 login and no Solo controls; initial anonymous session probe returns expected 401.
- Playwright CLI signed in successfully with the retained M0 disposable account after migration; browser showed the authenticated identity. No account recreation or password change was needed. City/GM browser flows are still pending their interface implementation.

Current next tasks: finish scope verification/log final results; connect real multiplayer server selection/join, city plots/jobs/ledger and GM controls in PL/EN; validate browser/two-account/restart flows; complete M1 gate, then M2 survival. No blockers requiring user input. Full 1.0 goal remains active with the approved scope amendment.

## M1 — Playable multiplayer city (verified locally, 2026-11-26)

The preceding goal turn made progress by applying the approved scope and delivering verified reusable backend services. This turn completed their real UI, fixed discovered bugs and executed the M1 acceptance gates. M1 is a milestone, not 1.0/MVP final delivery.

Implemented:
- Multiplayer server list/join with permanent faction choice and persisted city selection. Ordinary players cannot create worlds or access development/GM controls.
- Real resource reserves, twelve designated plots across three rings, central generator, building details/authoritative quotes, upgrades, construction capacity/workforce, live timers, cancellation/refund explanations, active queue and paginated ledger. Plot unlocks and all prices come from the versioned server rules.
- Initial GM interface: fixed-speed public/development server creation, development-only audited time advancement/resource generation, paginated audit with action details. Full GM moderation/catalog/event/scenario-template functionality remains M7–M10 work.
- Generated OpenAPI response/request types, TanStack Query polling/invalidation, account-scoped cache clearing, session-expiry/error/loading/empty states, accessible labels/focus/navigation and responsive PL/EN. No fake controls for later systems.
- Client transport retries preserve UUID/payload; uncertain orders survive reload in sessionStorage and block new commands in that tab until their original result is retried. Exact positive milli-unit resource input accepts PL/EN decimal separators.

Discovered issues fixed with regression tests:
- CSRF rotation on every session read could invalidate another tab. CSRF now stays stable per opaque session and rotates with login; legacy sessions upgrade once. No schema/data reset.
- Cancellation could overflow storage after a development grant; refunds now respect free capacity and the UI explains the limit.
- Recent-history truncation could hide an older still-active job/workforce reservation; active jobs are ordered before bounded history.
- Whitespace-only padding could bypass minimum city/server-name lengths; command schemas trim before validation.
- Scientific notation in a fractional resource input could be misparsed; the field now accepts explicit PL/EN decimals and exact integer parsing, with tests for precision/unsafe/nonpositive input.

Actual verification:
- `docker compose run --rm test .venv/bin/pytest -q`: 14 passed in 13.02s, including simultaneous spend, duplicate receipts, isolation/roles, worker rollback/fresh-process retry, storage/history and concurrent session tests. One upstream Starlette/AnyIO deprecation warning remains.
- Verification image `.venv/bin/ruff check app tests migrations`: all checks passed. `.venv/bin/mypy app`: success across 20 source files.
- `pnpm test`: 2 Node catalog/recursive PL/EN/placeholder tests and 6 Vitest tests passed. Vitest verifies exact input parsing plus identical command UUID/body after response loss, bounded uncertainty, definite business rejection and malformed success handling.
- `pnpm build`: TypeScript passed and Vite built 101 modules; JS 315.55 kB (98.15 kB gzip), CSS 8.20 kB. Vite emits upstream TanStack `use client` directive warnings in this client-only SPA; build succeeds. No warning was treated as a failed check or silently hidden.
- `docker compose exec -T db createdb -U ironwinter ironwinter_m1_empty`, then verification-image Alembic upgrade/check against that database: full 0001→0003 chain succeeded on empty PostgreSQL; no schema drift. Earlier populated-M0 and draft-M1 upgrades remain verified. Existing local account/city data was retained.
- Exported OpenAPI and regenerated `apps/web/src/api/schema.d.ts`; frontend compiles against the updated speed/refund fields. CI includes unit/type/build/backend/migration/schema-drift checks; remote CI has not run.
- Final fresh OpenAPI/type exports compared byte-for-byte with the delivered files: both current. `git diff --check` passed apart from non-error Windows line-ending notices.
- `docker compose up -d --build`: passed. Final frontend-only rebuild/start passed; API/PostgreSQL/Redis healthy and worker/proxy running, proxy bound only to 127.0.0.1:8080.

Real browser pass (Playwright CLI, actual API/PostgreSQL; no mock game state):
- Audited bootstrap of the existing disposable M0 operator account, then GM-created development server ×10 → join/faction → Brass Hearth city → Coal Mine construction completes, steel 3000→2850.
- Command Center upgrade cancellation: reserved steel 930, refund 697.5; resulting steel 2617.5 and matching ledger rows. Subsequent upgrade plus GM advancement completed level 2, unlocked plots 9–10 and raised parallel capacity to four.
- Audited resource grant of 100.125 steel was exact; final UI also accepted `0,001` coal and showed 5000.001 with its audit entry.
- Desktop 1440×1000 and Polish mobile 390×844 visually inspected. Mobile document width equals viewport (390); no horizontal page overflow. Language/session/city persist after reload. Screenshot evidence: output/playwright/m1-city-desktop.png, m1-city-mobile-pl.png, m1-gm-desktop.png (ignored local artifacts).
- GM-created shared multiplayer server ×5: independent browser accounts established Foundry Gate (Black Oil) and Snow Junction (Iron Rail). Second player's mine/reservation reduced only its steel to 2850; first player remained at 3000 with no Coal Mine. Ordinary UI contained neither GM controls nor the development server. Second player's mine completed on the normal fixed-speed clock.
- Live restart drill: started generator upgrade, stopped API and worker, verified overdue job remained active at level 1 with zero completion notifications; started only the worker, verified completed level 2, exactly one completion notification and exactly one steel debit (-775000 milli-units); then restored API and recovered the browser city.
- Real post-commit transport fault: first construction committed, its response and automatic retry were dropped. UI showed uncertainty, preserved the original command across reload, and confirmed it after transport restoration. PostgreSQL showed one matching level-2 Coal Mine job, reserved steel 232500 milli-units, one completion notification; displayed steel 780.125. Reusable injection scripts are in tools/browser/ with reproduction steps.
- Expected network errors occurred only during deliberate API downtime/fault injection and the initial anonymous 401 probe. After restoring services/transport and reloading both sessions, both browser consoles reported zero errors/warnings. No user credentials were changed and no state was reset.

Changed files this turn: README.md; apps/server/app/{main.py,cities/service.py,worlds/{schemas,routes,service}.py}; apps/server/tests/{test_auth,test_city}.py; apps/web/{package.json,openapi.json,src/{main.tsx,style.css,locales.json,api/{client.ts,client.test.ts,schema.d.ts},game/{Game,Worlds,City,Admin,common}.tsx,game/{useCommand,quantity,quantity.test}.ts}}; package.json, pnpm-lock.yaml, tools/locales.test.mjs, tools/browser/*, assets/manifest.json, docs/{DECISIONS,PROGRESS,ROADMAP}.md.

Next: M2 production recipes/chains, automatic workforce with priorities, heat/generator power, regional scheduled weather, emergency reserves, deterministic piecewise offline integration at input/storage/job/weather boundaries, authoritative gross/net/depletion UI and offline recovery tests. Preserve immutable catalogs per world through explicit version handling. Full catalog, SMTP/account lifecycle, PvE/warfare/RPG/logistics/social/seasons, full GM panel, complete release E2E/security/load/monitoring/restore gates remain required; none are claimed complete. No blocker requires user input; the full approved 1.0 goal stays active.

## M2 — In progress, engine slice (2026-11-26)

Previous goal turn made progress: verified M1 was committed as 9e41fa4. This turn inspected the clean checkout and current requirements before adding M2 code. M2 is not accepted or production-connected yet.

- Added immutable game-data/catalog-v2.json (`survival-1`) with 13 functional economy/survival definitions, recipes, workforce sectors, utility/power/heat/storage/housing parameters and provisional survival rules. catalog-v1.json is untouched. Catalog parser now understands optional survival fields; legacy fingerprint regression passes. Default world creation remains foundation until integration is complete.
- Added pure app/economy/engine.py: integer inventory/residuals, coupled recipe throughput, bounded catch-up, priority/essential workforce allocation, protected utility buffers, power/heat/condition modifiers, input/storage boundary solving, canonical hourly physiology and recovery. No client input determines balances, rates or outcomes.
- Added pure app/weather/engine.py: seeded moving fronts, regional temperatures and uncertainty-bounded forecasts.
- Added tests/test_economy_engine.py. Local `.venv/Scripts/python.exe -m pytest tests/test_economy_engine.py -q`: 15 passed in 0.60s. Tests cover exact hourly source/upkeep/ledger conservation, recipe ratios/depletion, saturation with no waste of inputs, online/offline state equality at x1/x5/x10, eight-real-hour starter survival, empty-city recovery, bounded catch-up equivalence, unused utility refunds, weather replay/forecasts and invalid configuration/time.
- `.venv/Scripts/ruff.exe check app tests` passed; `.venv/Scripts/python.exe -m mypy app` passed across 22 source files after correcting an optional-plan type error. These results prove the pure engine slice, not the pending application integration.

Next required M2 work: validate broader recipe graph/property cases; persist typed economy snapshots, fractional balances, conditions and weather; migrate safely; wire settlement around every command/job/weather boundary and into worker; pause/resume construction when workforce is unavailable; expose authenticated controls and gross/net/depletion/reservation/forecast UI; add real PostgreSQL idempotency/restart/offline tests and browser checks. Preserve versioned foundation worlds and provide explicit development-world activation; do not silently back-charge legacy time. No milestone-completion claim yet.

### M2 checkpoint persistence and balance verification (2026-11-26)

- Added migration 0004, economy/weather models, strict versioned checkpoint serialization and real persistence/projection helpers. Balance residuals and plot conditions are normalized; snapshot JSON contains planning buffers and physiology accumulators without duplicate stocks/population/buildings. Database constraints reject cross-world checkpoints and out-of-range residuals. Forecast/front persistence cannot rewind on an older read.
- Added an internal audited development activation service: administrator only, idle foundation worlds only, immutable catalog snapshot, no retroactive upkeep. No HTTP activation route or player interface is exposed yet. Existing local gameplay remains on the verified M1 runtime/catalog; no user data was reset or production catalog silently changed.
- Expanded the pure suite to 20 tests, including 75 generated cities with resource conservation and split/whole replay equality, large-integer JSON restoration, and all 192 starter region/speed combinations. A 30-simulation-day single-city engine example takes 1233 segments (previous measured run about 0.108s); this is not a database/500-player load claim.
- Added five real PostgreSQL integration tests: explicit activation/audit/version preservation/no back-charge, read-only projection versus exact commit, ledger/balance/residual reconciliation and idempotent settlement, transaction rollback plus fresh-process recovery, role/public-world rejection, and database world/residual constraints.
- Starter probe `tools/survival_sweep.py` (`--baseline` for the initial draft): 20/192 initial cases below provisional thresholds; revised rules 0/192, minimum population 100, morale 840, condition 929. Measured inputs/hash/distributions/worst cases are saved in docs/balance/M2-starter-{baseline,revised}.json. Conservative fuel-dependent refuge and wear changes are recorded in DECISIONS.md; broader progression balance remains pending.

Actual final verification for this slice:
- `docker compose run --rm test .venv/bin/pytest -q`: **39 passed in 21.76s**, one upstream Starlette/AnyIO deprecation warning, no skipped tests.
- Verification-image `ruff check app tests migrations`: passed. `mypy app`: passed across 28 source files. `alembic check`: no new upgrade operations.
- Forward migration 0003→0004 on the populated isolated test database passed. Empty database ironwinter_m2_empty reached 0004 through the complete migration chain; version was rechecked with PostgreSQL. Main local application database was left on its verified M1 schema/runtime until integration is ready.
- No frontend/API surface changed in this slice, so no new browser behavior is claimed. M1 browser evidence remains above; M2 browser and frontend gates are outstanding.

Changed files: apps/server/app/{content.py,cities/models.py,simulation/models.py,worlds/{models,service}.py,economy/*,weather/*}; apps/server/migrations/{env.py,versions/0004_survival_checkpoints.py}; apps/server/tests/{__init__.py,test_economy_engine.py,test_economy_persistence.py}; game-data/catalog-v2.json; tools/survival_sweep.py; docs/{DECISIONS,PROGRESS}.md and docs/balance/*.

Next: combine economy and construction/repair in one chronological kernel, then worker catch-up and command settlement, version-aware views and real PL/EN controls. Reuse the tested engine/checkpoints; do not activate them in the running application before these paths are connected. M2 and IRONWINTER 1.0 remain incomplete. No blocker requires user input.
