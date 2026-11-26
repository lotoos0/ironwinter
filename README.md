# IRONWINTER
Heat is life. Fuel is power. Steel is survival.

Implementation is in progress. This is not a 1.0 release. The local application includes multiplayer server joining, persistent cities/plots/reserves, transactional construction/upgrade/cancellation, a resource ledger and initial audited GM tools. Production/survival, warfare and subsequent systems remain roadmap work. See [progress](docs/PROGRESS.md) for verified scope and remaining work.
IRONWINTER 1.0 is multiplayer first. Player-created Solo worlds, civilization AI and player pause/speed controls are deferred to [v1.1+](docs/POST_RELEASE.md). All multiplayer, NPC/PvE and GM requirements remain in the [Definition of Done](docs/DEFINITION_OF_DONE.md). One human can play/test through PvE on the multiplayer server.

## Local startup

Install Docker Desktop/Compose, copy `.env.example` to `.env`, then run:

```sh
docker compose up -d --build
```

Open http://localhost:8080. Only the proxy binds a host port, on loopback. PostgreSQL and Redis remain on the internal container network. The migration service must finish successfully before API/worker startup. Development credentials must be replaced before any LAN/public operation. No public deployment is configured or authorized.

## Verification

Node 22, pnpm 10.8.1, Python 3.12, uv 0.6.17:

```sh
pnpm install --frozen-lockfile
pnpm typecheck
pnpm test
pnpm build
cd apps/server
uv sync --frozen
uv run ruff check app tests migrations
uv run mypy app
```

For isolated PostgreSQL/Redis integration checks, from the repository root after local startup (create the test database once):

```sh
docker compose exec -T db createdb -U ironwinter ironwinter_test
docker compose build test
docker compose run --rm test .venv/bin/alembic upgrade head
docker compose run --rm test
docker compose run --rm test .venv/bin/alembic check
```

The test service uses a separate database and Redis logical database 15. CI runs equivalent backend checks against disposable PostgreSQL/Redis services. Do not point integration tests at an operator database.

Authentication has registration, Argon2id password hashing, revocable opaque sessions, origin/CSRF checks, and Redis-backed account throttling. Email verification/reset, IP-wide abuse limits, and account lifecycle controls remain required before public launch. Players select an operator-created server and establish one city with a permanent faction per season. The city interface exposes real server costs, plots, jobs, refunds and ledger entries. Additional unimplemented game systems are not represented by fake navigation controls.

## Local operator setup (M1)

Register the intended local operator account first. After rebuilding/migrating the M1 stack, grant its role explicitly from the host (replace the example address):

```sh
docker compose exec -T api .venv/bin/python -m app.admin.bootstrap grant-role operator@example.com --reason "Local development operator setup"
docker compose exec -T api .venv/bin/python -m app.admin.bootstrap create-world --actor operator@example.com --name "Development Winter" --mode development --speed 10 --reason "Local deterministic scenario testing"
```

World creation is administrator-only; public multiplayer worlds use `--mode public` and fixed server-configured speed 1/5/10. Development worlds are visible only to administrators. The Game Master screen creates servers and, with a development city selected, advances simulation, generates test resources and displays the audit. Authenticated `/api/v1/admin/worlds/{world_id}/advance` and `/resources` commands require a CSRF token, UUID Idempotency-Key and recorded reason, and reject public worlds. API resources use integer milli-units; the UI converts exact PL/EN decimal input and records grants in the ledger. These are local/test operator tools, not Solo controls. The complete GM panel, scenario templates and PvE progression remain required later milestones.

The browser retains an uncertain command's original UUID/body across reloads in sessionStorage and offers a safe retry; it does not invent local balance changes. Session/CSRF secrets are not stored there. API types are generated from FastAPI OpenAPI: run `uv run python -m app.export_openapi ../web/openapi.json` from apps/server, then `pnpm --dir apps/web api:generate` from the root after an API schema change.

## Survival (M2)

New operator-created worlds use the immutable survival catalog by default. City production uses real recipes, automatically allocated workers, heat/power/condition limits, food/fuel reservations and seeded regional weather. The city shows spendable versus reserved stock, gross/net rates, approximate depletion, forecasts and building condition. Configure generator duty, reserve targets and sector priorities through the survival panel. Damaged structures expose a real repair quote; construction and repair pause when a full crew is unavailable and resume without another charge. Offline catch-up uses the same integer simulation and durable checkpoints as online play.

Existing foundation worlds keep their original rules. In an idle development world, the GM survival activation form explicitly starts the new catalog without charging prior foundation time. This is audited and unavailable in public worlds. Host CLI `create-world --ruleset foundation-1` can create compatibility scenarios; its default is survival-1. Development time/resource controls remain isolated from ordinary multiplayer. M3–M10, including warfare/PvE and the complete release gates, remain unfinished; this is not IRONWINTER 1.0.
