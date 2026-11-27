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

New operator-created worlds use the immutable military-1 catalog, which includes survival. City production uses real recipes, automatically allocated workers, heat/power/condition limits, food/fuel reservations and seeded regional weather. The city shows spendable versus reserved stock, gross/net rates, approximate depletion, forecasts and building condition. Configure generator duty, reserve targets and sector priorities through the survival panel. Damaged structures expose a real repair quote; construction and repair pause when a full crew is unavailable and resume without another charge. Offline catch-up uses the same integer simulation and durable checkpoints as online play.

Existing worlds keep their original rules. In an idle foundation development world, the GM survival activation form explicitly starts survival without charging prior foundation time. This is audited and unavailable in public worlds. Host CLI `create-world --ruleset foundation-1` or `--ruleset survival-1` can create compatibility scenarios; its default is military-1. Development time/resource controls remain isolated from ordinary multiplayer. M4–M10, including exploration/PvE and the complete release gates, remain unfinished; this is not IRONWINTER 1.0.

## Military and battle reports (M3)

New worlds default to `military-1` in GM/API/CLI. These worlds expose real barracks/factories and a PL/EN Military screen: quoted recruitment with manpower reservation, condition/heat/power/worker-limited training, cancellation, garrison/field armies, conserved unit transfers and confirmed demobilization. The server derives mobilization from pending jobs and ready troops, so people cannot work and serve simultaneously. Army ration/fuel demand and supplied readiness are visible; civilian emergency food reserves take priority.

The deterministic aggregate combat engine and 29-unit catalog are tested. On development servers, the audited GM skirmish form uses a real army against configured test units and applies actual casualties/population/defense damage atomically. It requires loss confirmation. Private Battle reports show participants, losses and phase modifiers; verify exact replay without applying losses again. Production worlds reject these scenario controls. Real travel/NPC encounters and protected public PvP arrive in later milestones; no unrestricted attack shortcut is exposed. Existing worlds retain their catalog snapshots. Exact verification and remaining work are in docs/PROGRESS.md.

## Exploration preview (M4 in progress)

Select `exploration-1` explicitly in GM/CLI to create an isolated preview world. It includes military/survival and a deterministic 256×256 map with 64 weather regions, separated settlement positions and nearby coal/ore/food sites. New cities receive map coordinates before their economy starts. Existing world rules and weather regions are unchanged; the default remains military-1 until all M4 gates pass.

The real World map screen supports tile inspection, keyboard selectors/direction controls, dragging and zooming. Map responses contain only current city/scout vision or timestamped stored observations; unknown fields contain no terrain/contacts. Historical contacts do not update invisibly. PixiJS loads on demand and uses its static CSP implementation; the no-eval policy remains in place.

To scout, recruit troops, create a field army in Military and transfer troops into it. Select a destination on the map, review the server's return-trip time and food/fuel quote, then dispatch. The field army stays mobilized, travels at its slowest unit's speed with terrain/cold effects, observes tiles and returns automatically. Carried supplies consume continuously and unused fractions return within city storage capacity. Civilian food targets remain protected; increase production or adjust reserve settings if dispatch cannot reserve supplies. The map shows live nearby scout vision and keeps timestamped explored observations afterward. Mission history and deployed status persist through restart. Rail units require connected tracks, to be delivered with logistics. Real NPC encounters and carried loot are available in frontier-1 below; raids, further expedition operations and outposts remain pending. An outbound army can be recalled from mission history; it finishes its current segment, abandons the target and returns physically, retaining the original reservation and refunding only actual remaining supplies. This preview does not complete M4 or 1.0.

## NPC frontier preview (M4 in progress)

Select `frontier-1` explicitly in GM/CLI for a new preview world with NPC population rules. Existing worlds keep their catalog snapshots and the default remains military-1. The world starts with 625 separated nearby raider sites, one depot in each of 64 weather regions and 16 automaton sites. Their bounded, timed growth runs through the worker even without city memberships; it does not require full civilization AI.

Scout a site to record its type, phase, stage, garrison and last-known next activity. Orange diamonds mark observed NPC locations. Outside current vision, old observations stay unchanged until a new patrol visits; the next-activity time is historical intelligence, not a live countdown. Shared camp events and all scout arrivals are processed by simulation time, with camp changes before equal-time arrivals, regardless of which city command triggers catch-up. Reads expose pending catch-up rather than displaying unprocessed future state. Select an observed active site, choose the combat expedition operation, review the server quote and confirm possible casualties. Arrival resolves a deterministic real battle and records a private replayable report. Survivors carry loot within their actual remaining cargo capacity; only physical return credits city storage. Defeated camps become ruins and respawn on the independent world clock. Supply shortages slow fuel-dependent travel and cause bounded hourly hunger losses. Mission history shows loaded/delivered/abandoned cargo and actual outcomes. Outbound expeditions can be recalled before arrival; arrival already resolved by the authoritative queue cannot be undone. Raids, expedition variety/cooperative bosses and outposts remain pending; this is not a complete PvE release.


## Raider defense preview (M4 in progress)

Create an explicit `raids-1` world through GM/CLI for the frontier rules plus private NPC warnings. Existing worlds remain unchanged and new worlds still default to the verified military-1 catalog. New cities receive 72 real hours of NPC raid grace at each server speed; raider departures are announced at least six real hours ahead. The NPC threats panel shows warning/departure/arrival/withdrawal and links to source intelligence and private reports.

A preemptive expedition can defeat the warned camp before departure and cancel the raid. Otherwise an actual part of its garrison marches to the city; only the city garrison and operating fortifications defend automatically. On a raider victory, losses are bounded by ten percent of unreserved stocks and surviving cargo. Reserved survival buffers stay protected. Survivors return physically; stolen goods reach the same surviving camp generation as recoverable salvage. A later player expedition must bring any recovered goods back to the city. Subsequent patrol checks wait at least 48 real hours after resolution. These provisional values are not a release balance certification or the later PvP protection system.

Raid history and combat effects are durable, private and exactly-once across retries. The shared world queue orders camp changes, player arrivals, then raid boundaries. No AI civilization, player clock control or public deployment is introduced. Expedition variety/cooperative bosses and outposts remain unfinished M4 work; M5–M10 remain required.


## Cooperative boss preview (M4 in progress)

Create an explicit `expeditions-1` world through GM/CLI for raids/frontier plus 16 Industrial Colossus sites. Existing worlds are not upgraded. Discover a site through normal scouting: observed health is timestamped intelligence, not hidden live data. Coordinate successive expeditions against persistent wounds; the authored boss force does not grow or heal within its generation. Each player's actual damage, including failed sorties, contributes to their share of the seeded reward pool. A last hit gives no special reward.

After defeat, each participant sees only their private allocated/remaining share on the world map. Use Plan reward collection, choose a stationed field army and review its real supply quote. The army must reach the ruins before the boss's configured 48-simulation-hour respawn. Only surviving cargo capacity can be loaded, so multiple trips may be needed. The source entitlement decreases at physical pickup; city resources increase only after the army returns. Mission history distinguishes carried, delivered and abandoned cargo. Old entitlements expire independently of new generations.

Two-player PostgreSQL integration verifies contribution, privacy, partial pickup/delivery, expiry and crash rollback; the local browser also defeated the unmodified three-Mammoth boss using real trained troops and delivered a partial reward without artificial unit/resource grants. This is a functional preview, not final balance or 1.0 acceptance. All six outpost types are available in outposts-1 below; wider M4 progression checks and M5–M10 remain required.


### M4 outposts preview

Create an explicit `outposts-1` development/multiplayer world through GM/CLI; existing worlds retain their exact catalog and the default remains `military-1` until wider M4 acceptance. Upgrade Command Center to2, build the prerequisites and train an actual carrier army. On a known vacant map tile, choose an eligible outpost type/name and review the crew, kit, startup stock and full-trip supply quote. A Supply Crawler carries a nearby x1 founding kit; faster worlds require more actual transport capacity for their real-hour startup reserves. Dispatch assigns existing workers and reserves real goods; ownership/production begins only at physical arrival. Recall/failed claims return remaining goods and crew, while loss of the escort loses them.

Your outposts lists remote stores, current constrained net production, crew reserves and collection targets. Use Supply outpost, Collect production or Upgrade outpost to quote and dispatch a real owned army. Deliver only food, heating coal and actual recipe inputs. Collection protects essential reserves and credits city storage only after return. Excess deliveries and stale upgrade kits return with the carrier. Blue map flags and owner lookout circles respect fog; other players never receive your private remote inventory or crew. All six types have real production effects; see CONTENT_CATALOG.md. Desktop/mobile PL/EN forms accept comma or dot decimals exactly. Capture remains dependent on protected multiplayer hostility in M7. This preview does not finish M4 balancing or IRONWINTER1.0.
