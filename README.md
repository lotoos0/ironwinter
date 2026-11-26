# IRONWINTER
Heat is life. Fuel is power. Steel is survival.

Implementation is in progress. This is not a 1.0 release. See [progress](docs/PROGRESS.md) for verified scope and remaining work.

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

The current authentication foundation has registration, Argon2id password hashing, revocable opaque sessions, origin/CSRF checks, and Redis-backed account throttling. Email verification/reset, IP-wide abuse limits, and account lifecycle controls remain required before public launch. The UI reports unfinished world access explicitly.
