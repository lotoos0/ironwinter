# Implementation status
## Status — 2026-11-26

IRONWINTER 1.0 is not complete. M0 foundation acceptance passed locally; M1 is next. M1–M10 are not implemented. No public deployment or push performed.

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
- Proceed to M1: immutable starter catalog, authenticated world creation/join, world-scoped city/plots/balances/ledger, fixed-point game clock, transactional idempotent upgrades, durable jobs/worker, real city UI, concurrent spending and restart tests.
- Preserve approved decisions; do not claim 1.0 until all M10 release gates execute successfully.
