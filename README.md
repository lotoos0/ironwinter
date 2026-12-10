# IRONWINTER
Heat is life. Fuel is power. Steel is survival.

Implementation is in progress. This is not a 1.0 release. M0�M5 are verified locally: multiplayer cities, deterministic economy/survival, military/PvE/exploration/outposts, commanders/equipment/factions/research and audited GM controls. M6 adds explicit market and railway previews with real physical transport, payments and PL/EN UI. Air logistics, protected interception, multiplayer society, hardening, seasons and release gates remain roadmap work. See [progress](docs/PROGRESS.md) for exact evidence and remaining work.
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

New operator-created worlds default to immutable civic-progression-1 (accepted M5), including survival, military, exploration/PvE, outposts and RPG/research progression. City production uses real recipes, automatically allocated workers, heat/power/condition limits, food/fuel reservations and seeded regional weather. The city shows spendable versus reserved stock, gross/net rates, approximate depletion, forecasts and building condition. Configure generator duty, reserve targets and sector priorities through the survival panel. Damaged structures expose a real repair quote; construction and repair pause when a full crew is unavailable and resume without another charge. Offline catch-up uses the same integer simulation and durable checkpoints as online play.

Existing worlds keep their original rules. In an idle foundation development world, the GM survival activation form explicitly starts survival without charging prior foundation time. This is audited and unavailable in public worlds. Host CLI `create-world --ruleset foundation-1` or `--ruleset survival-1` can create compatibility scenarios; its default is civic-progression-1. Development time/resource controls remain isolated from ordinary multiplayer. M6–M10 and the complete release gates remain unfinished; this is not IRONWINTER 1.0.

## Military and battle reports (M3)

New worlds default to `civic-progression-1` in GM/API/CLI, including the military rules. These worlds expose real barracks/factories and a PL/EN Military screen: quoted recruitment with manpower reservation, condition/heat/power/worker-limited training, cancellation, garrison/field armies, conserved unit transfers and confirmed demobilization. The server derives mobilization from pending jobs and ready troops, so people cannot work and serve simultaneously. Army ration/fuel demand and supplied readiness are visible; civilian emergency food reserves take priority.

The deterministic aggregate combat engine and 29-unit catalog are tested. On development servers, the audited GM skirmish form uses a real army against configured test units and applies actual casualties/population/defense damage atomically. It requires loss confirmation. Private Battle reports show participants, losses and phase modifiers; verify exact replay without applying losses again. Production worlds reject these scenario controls. Real travel/NPC encounters are available in M4; protected public PvP belongs to M7; no unrestricted attack shortcut is exposed. Existing worlds retain their catalog snapshots. Exact verification and remaining work are in docs/PROGRESS.md.

## Exploration (M4 verified locally)

Select `exploration-1` explicitly in GM/CLI to create an isolated preview world. It includes military/survival and a deterministic 256×256 map with 64 weather regions, separated settlement positions and nearby coal/ore/food sites. New cities receive map coordinates before their economy starts. Existing world rules and weather regions are unchanged; the current default civic-progression-1 includes these rules.

The real World map screen supports tile inspection, keyboard selectors/direction controls, dragging and zooming. Map responses contain only current city/scout vision or timestamped stored observations; unknown fields contain no terrain/contacts. Historical contacts do not update invisibly. PixiJS loads on demand and uses its static CSP implementation; the no-eval policy remains in place.

To scout, recruit troops, create a field army in Military and transfer troops into it. Select a destination on the map, review the server's return-trip time and food/fuel quote, then dispatch. The field army stays mobilized, travels at its slowest unit's speed with terrain/cold effects, observes tiles and returns automatically. Carried supplies consume continuously and unused fractions return within city storage capacity. Civilian food targets remain protected; increase production or adjust reserve settings if dispatch cannot reserve supplies. The map shows live nearby scout vision and keeps timestamped explored observations afterward. Mission history and deployed status persist through restart. Rail units require connected tracks, to be delivered with logistics. Real NPC encounters and carried loot are available in frontier-1 below; raids, cooperative bosses and all six outposts are included in the current default. An outbound army can be recalled from mission history; it finishes its current segment, abandons the target and returns physically, retaining the original reservation and refunding only actual remaining supplies. M4 evidence and measurement limits are recorded in docs/M4_ACCEPTANCE.md; 1.0 remains unfinished.

## NPC frontier preview (legacy selectable rules)

Select `frontier-1` explicitly in GM/CLI for a new preview world with NPC population rules. Existing worlds keep their catalog snapshots and the current default is civic-progression-1. The world starts with 625 separated nearby raider sites, one depot in each of 64 weather regions and 16 automaton sites. Their bounded, timed growth runs through the worker even without city memberships; it does not require full civilization AI.

Scout a site to record its type, phase, stage, garrison and last-known next activity. Orange diamonds mark observed NPC locations. Outside current vision, old observations stay unchanged until a new patrol visits; the next-activity time is historical intelligence, not a live countdown. Shared camp events and all scout arrivals are processed by simulation time, with camp changes before equal-time arrivals, regardless of which city command triggers catch-up. Reads expose pending catch-up rather than displaying unprocessed future state. Select an observed active site, choose the combat expedition operation, review the server quote and confirm possible casualties. Arrival resolves a deterministic real battle and records a private replayable report. Survivors carry loot within their actual remaining cargo capacity; only physical return credits city storage. Defeated camps become ruins and respawn on the independent world clock. Supply shortages slow fuel-dependent travel and cause bounded hourly hunger losses. Mission history shows loaded/delivered/abandoned cargo and actual outcomes. Outbound expeditions can be recalled before arrival; arrival already resolved by the authoritative queue cannot be undone. Raids, cooperative bosses and all six outposts are included in the current default; release-wide balance remains pending.


## Raider defense preview (legacy selectable rules)

Create an explicit `raids-1` world through GM/CLI for the frontier rules plus private NPC warnings. Existing worlds remain unchanged and new worlds default to the cumulative civic-progression-1 catalog. New cities receive 72 real hours of NPC raid grace at each server speed; raider departures are announced at least six real hours ahead. The NPC threats panel shows warning/departure/arrival/withdrawal and links to source intelligence and private reports.

A preemptive expedition can defeat the warned camp before departure and cancel the raid. Otherwise an actual part of its garrison marches to the city; only the city garrison and operating fortifications defend automatically. On a raider victory, losses are bounded by ten percent of unreserved stocks and surviving cargo. Reserved survival buffers stay protected. Survivors return physically; stolen goods reach the same surviving camp generation as recoverable salvage. A later player expedition must bring any recovered goods back to the city. Subsequent patrol checks wait at least 48 real hours after resolution. These provisional values are not a release balance certification or the later PvP protection system.

Raid history and combat effects are durable, private and exactly-once across retries. The shared world queue orders camp changes, player arrivals, then raid boundaries. No AI civilization, player clock control or public deployment is introduced. Cooperative bosses and outposts are included in the current default; M5–M10 remain required.


## Cooperative boss preview (legacy selectable rules)

Create an explicit `expeditions-1` world through GM/CLI for raids/frontier plus 16 Industrial Colossus sites. Existing worlds are not upgraded. Discover a site through normal scouting: observed health is timestamped intelligence, not hidden live data. Coordinate successive expeditions against persistent wounds; the authored boss force does not grow or heal within its generation. Each player's actual damage, including failed sorties, contributes to their share of the seeded reward pool. A last hit gives no special reward.

After defeat, each participant sees only their private allocated/remaining share on the world map. Use Plan reward collection, choose a stationed field army and review its real supply quote. The army must reach the ruins before the boss's configured 48-simulation-hour respawn. Only surviving cargo capacity can be loaded, so multiple trips may be needed. The source entitlement decreases at physical pickup; city resources increase only after the army returns. Mission history distinguishes carried, delivered and abandoned cargo. Old entitlements expire independently of new generations.

Two-player PostgreSQL integration verifies contribution, privacy, partial pickup/delivery, expiry and crash rollback; the local browser also defeated the unmodified three-Mammoth boss using real trained troops and delivered a partial reward without artificial unit/resource grants. This is a functional preview, not final balance or 1.0 acceptance. All six outpost types are available in outposts-1 below; the finite M4 progression evidence is in docs/M4_ACCEPTANCE.md; M5–M10 remain required.


### M4 outposts

New development/multiplayer worlds use `outposts-1` through GM/API/CLI; existing worlds retain their exact catalog. Upgrade Command Center to2, build the prerequisites and train an actual carrier army. On a known vacant map tile, choose an eligible outpost type/name and review the crew, kit, startup stock and full-trip supply quote. A Supply Crawler carries a nearby x1 founding kit; faster worlds require more actual transport capacity for their real-hour startup reserves. Dispatch assigns existing workers and reserves real goods; ownership/production begins only at physical arrival. Recall/failed claims return remaining goods and crew, while loss of the escort loses them.

Your outposts lists remote stores, current constrained net production, crew reserves and collection targets. Use Supply outpost, Collect production or Upgrade outpost to quote and dispatch a real owned army. Deliver only food, heating coal and actual recipe inputs. Collection protects essential reserves and credits city storage only after return. Excess deliveries and stale upgrade kits return with the carrier. Blue map flags and owner lookout circles respect fog; other players never receive your private remote inventory or crew. All six types have real production effects; see CONTENT_CATALOG.md. Desktop/mobile PL/EN forms accept comma or dot decimals exactly. Capture remains dependent on protected multiplayer hostility in M7. M4 is verified locally within the documented measurement limits; full release balancing and IRONWINTER1.0 remain pending.


## Research and commanders

New GM/API/CLI worlds default to cumulative `civic-progression-1`. Build Command Center2 and a Research Institute for the independent research queue. Forty technologies span six branches, with shared and faction prerequisites, actual unit/building unlocks and bounded effects. Begin/cancel uses real resources; staffing, heat, power and condition affect completion. Research-post support requires actual operating posts and physically delivered inputs. Mission bonuses freeze at dispatch and persist through recall/loss. Review faction strengths and costs before irreversible settlement.

Recruit ordinary rotating candidates with credits or earn the research/returned-PvE requirements for special Legendary/Mythic commanders. Assign one army, industry or research role; earn diminishing XP through relevant combat, completed research or paid crafting. Learn skills and equip six physical gear slots. Crafting requires an operating workshop and advanced recipes require research. Expedition equipment occupies cargo and reaches city inventory only on physical return. Deployed-army changes are locked; defeat causes bounded recovery, preserving progression and gear. Reports retain original effects for exact replay. All controls are available in Polish and English.

M5 is verified locally; see docs/M5_ACCEPTANCE.md and measured full-tree/Mythic faction reports for exact evidence and finite limits. Explicit older rules remain selectable and every existing world keeps its immutable catalog. Continue M6 physical logistics/market/rail/air/interception. Protected player capture integrates in M7, seasonal gear/reset in M9 and full-game balance/security/load/restore/release gates in M10. This is not IRONWINTER1.0 acceptance or public deployment.


## Logistics previews (M6)

Operators can explicitly select `market-1`, `rail-1`, `field-supply-1`, `friendly-supply-1` or `diplomacy-1`, `city-combat-1` or `commander-capture-1` in the Game Master screen, administrator API or local `create-world --ruleset rail-1` CLI. `rail-1` adds the authored Railway Station, paid physical tracks/repairs, separate network/land permissions and real train delivery/recall/disruption. Players discover contacts through actual scouting; track work and convoys consume real resources and supplies. Existing worlds are never rewritten, and the default remains `civic-progression-1`. `field-supply-1` adds same-owner physical food/fuel courier meetings with capacity-aware immutable receipts and physical return. `friendly-supply-1` adds explicit recipient/supplier consent and physical cross-player handover with immutable authorization and revocation. `diplomacy-1` adds bilateral treaties and immutable beginner protection with political declaration consequences; declaring war does not send an army. `city-combat-1` adds physical city attacks, bounded physically returned loot and qualifying defender recovery. `commander-capture-1` adds actual PvP troop-annihilation commander custody, automatic24-real-hour release, fixed100-credit-per-level optional ransom, captor free release and private PL/EN histories. Captor cannot take ownership, choose price or extend the deadline; progression/gear survive. Full payment must fit the recipient treasury. Local main schema is0034 after a validated backup, full isolated restore/upgrade and compatible activation; all31older world bindings are unchanged. Protected convoy interception, reinforcement/escort and complete alliances/chat/moderation remain required. See [rail evidence](docs/M6_RAIL_ACCEPTANCE.md) and [market evidence](docs/M6_MARKET_ACCEPTANCE.md). Full M6 and public release are not complete.

Local updates must rebuild the migration image as well as runtime images: `docker compose build migrate api worker web`. Stop writers, create and validate a backup, run the new migration image, verify the expected SQL alembic_version explicitly and compare retained world/catalog bindings before resuming services. A stale separately tagged migrator can report success at an older head; Alembic check and HTTP readiness alone do not prove the expected revision. Archive listing validation does not replace the required full restore drill.

The `interception-1` new-world preview is also selectable in GM/API/local CLI. It adds paid physical patrols, current-sight/treaty/protection checks, owned deterministic field reports, capacity-bounded carried loot, escrow settlement and stationary supply. Backed-up local rollout to schema0039 preserves all32older world bindings; one compiled-GM developmentx10 check creates the33rd world. Default M5 stays unchanged. See `docs/INTERCEPTION_ACCEPTANCE.md`; reinforcement/escort and complete alliances/chat/moderation remain unfinished, and this preview is not IRONWINTER1.0 or a public deployment.
