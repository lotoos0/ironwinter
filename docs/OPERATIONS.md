# Operations

The Compose stack is intended for local development and isolated acceptance. The checked-in proxy binds to loopback. Keep that boundary while rehearsing release operations. Public launch requires the operator approval and release gates in [DEFINITION_OF_DONE.md](DEFINITION_OF_DONE.md).

## Prepare a candidate

Record the Git commit, expected Alembic revision, and current world-to-catalog bindings with the candidate. Keep the environment file and backups outside version control. Replace the example credentials on every shared or persistent installation. Keep `DATABASE_URL` and `POSTGRES_PASSWORD` in sync. Configure the exact browser origin in `APP_ORIGIN` and use `COOKIE_SECURE=true` when serving over HTTPS.

Run the verification gates in [TESTING.md](TESTING.md). Build the migration service along with the API, worker and web images so the migrator has the same revision as the API.

```sh
docker compose build migrate api worker web
```

## Back up and verify a restore

Schedule an upgrade window and stop the ingress and database writers before taking the upgrade backup. Save the schema revision and world bindings from the quiesced database for comparison. Create a protected directory such as the ignored `.tools/` directory and replace the example backup name with a unique one.

```sh
docker compose stop web api worker
docker compose exec -T db psql -U ironwinter -d ironwinter -Atc 'SELECT version_num FROM alembic_version' > .tools/ironwinter-schema.txt
docker compose exec -T db psql -U ironwinter -d ironwinter -Atc 'SELECT id, catalog_id FROM worlds ORDER BY id' > .tools/ironwinter-bindings.txt
docker compose exec -T db pg_dump -U ironwinter -d ironwinter -Fc -f /tmp/ironwinter-upgrade.dump
docker compose exec -T db pg_restore --list /tmp/ironwinter-upgrade.dump
docker compose cp db:/tmp/ironwinter-upgrade.dump .tools/ironwinter-upgrade.dump
```

Restore into a freshly named isolated database. If the name already exists, choose another. Confirm the schema revision and compare world/catalog bindings, seasons, standings, medals and quest claims with the stopped baseline. Rehearse the upgrade and readiness against the restored database before touching the original. Record the elapsed dump and restore times and secure the copy according to the operator's backup policy. The archive listing checks that the archive can be read. Restoring it checks that the data can be loaded.

```sh
docker compose exec -T db createdb -U ironwinter -T template0 ironwinter_upgrade_rehearsal
docker compose exec -T db pg_restore -U ironwinter --exit-on-error --no-owner --no-acl -d ironwinter_upgrade_rehearsal /tmp/ironwinter-upgrade.dump
docker compose exec -T db psql -U ironwinter -d ironwinter_upgrade_rehearsal -Atc 'SELECT version_num FROM alembic_version'
docker compose run --rm --no-deps migrate sh -c 'export DATABASE_URL=${DATABASE_URL%/*}/ironwinter_upgrade_rehearsal; .venv/bin/alembic upgrade head && .venv/bin/alembic check'
```

## Migrate and restart

After the rehearsal passes, run the packaged migration service while writers remain stopped. Compare the database revision with the candidate and verify the retained catalog bindings before restarting.

```sh
docker compose run --rm migrate
docker compose exec -T db psql -U ironwinter -d ironwinter -Atc 'SELECT version_num FROM alembic_version'
docker compose up -d api worker
docker compose ps
```

Once the API is healthy and the worker is running, start the loopback proxy with `docker compose up -d web`. Confirm readiness through the proxy, sign in with an operator account and verify that the worker resumes processing on an existing world. If migration or verification fails, stop ingress and writers. Restore the backup into a clean database and verify the original revision and data before switching the preserved previous images to it. Keep the failed database available for diagnosis.

## Monitor

- Check `/api/v1/health/ready` through the proxy for dependency and schema readiness.
- In the GM panel, check the worker heartbeat and the selected world's event lag. The heartbeat is based on wall time. Event lag is based on the world's simulation clock. A fresh worker heartbeat can coexist with a lagging world.
- During acceptance, record resource usage, application latency, database lock waits and scheduled-event lag under the workload in [TESTING.md](TESTING.md). Use database and worker logs to investigate sustained lag. Record the world and catalog, clock speed, sample interval and a time window.

## New multiplayer seasons

On an upgraded stack select Multiplayer with seasons and alliances in the GM panel or pass `--mode public --ruleset multiplayer-1` to the operator create-world command. Choose a fixed speed and optionally set `--season-days` (90 to 180, default 120). Keep the default ruleset unchanged for existing automation. Public worlds reject manual clocks, scenario seeds, time advances and resource generation. Operators can open a successor after the worker finishes the archive. For the panel select the archived city first. The authenticated operator rollover endpoint also works without a city. Public mode on a local instance does not publish that instance to the internet.
