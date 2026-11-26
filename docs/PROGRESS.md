# Implementation status
## Status — 2026-11-26

IRONWINTER 1.0 is not complete. M0 foundation acceptance passed locally (local commit c2ac469). M1 is in progress: multiplayer city/backend services and tests exist; city/GM UI and full M1 acceptance are still pending. M2–M10 are not implemented. The owner's multiplayer-first scope is binding; Solo/full civilization AI is deferred to v1.1+. No public deployment or push performed.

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
