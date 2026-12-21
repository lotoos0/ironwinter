# Physical convoy escort — implementation in progress

Escort remains required for multiplayer 1.0. Internal simulation and persistence
are available for testing. The owned mission list displays approach, following,
return and completion in Polish and English and supports owner recall. Following
describes the assigned route. Combat admission still requires actual presence.
The Diplomacy screen connects consent, quotes and dispatch to the internal
HTTP API when the frozen catalog enables escorts. Public worlds require explicit multiplayer-1 selection for escorts.

## Development preview

`game-data/catalog-v29.json` (`support-1`) extends v28 with reinforcement
and escort rules. On schema 0051 administrators can select it for a new
development world through the GM panel, creation API or operator CLI.
Ordinary players cannot enter development worlds. The API and CLI reject
public selection. Switching the form to public clears this choice and
restores the default `civic-progression-1`. Existing worlds keep their bindings.

Leave `CATALOG_PATH` unset for normal multi-version operation. An explicit
override must exist and declare the exact requested version. The catalogs
`support-1` (v29), `alliance-1` (v30) and `multiplayer-1` (v31) require both
escort and reinforcement policies. V30 and v31 also require the alliance policy. An
unavailable or incompatible file fails world creation or survival activation
with HTTP 409 `catalog_unavailable`. Correct the configuration before retrying
the original command. A completed command replays its saved receipt even if
the source file later becomes unavailable.
The candidate uses the paid progression test limits in game time.

| Policy | Active grants | Active orders | Time limit | Search |
|---|---:|---:|---|---|
| Reinforcement | 32 | 16 | 3600 seconds stationed | — |
| Escort | 16 | 16 | 3600 seconds waiting | 16 rendezvous steps |

These are provisional values pending balance and operator review. The paid
air reinforcement and air, ground and rail escort tests inject the authored
file at world creation. Each scenario runs against its own frozen copy.
The air escort scenario exercises both roles concurrently in one world.

### Isolated migration rehearsal, 2026-12-13

The local 0039 database was streamed through `pg_dump -Fc` and
`pg_restore --exit-on-error --single-transaction` into a fresh database.
On the copy, Alembic upgraded to 0051 and `alembic check` found no pending
operations. The application table count grew from 53 to 69. The combined
SHA-256 of the original 53 tables matched before and after the upgrade.
Each table digest covered its sorted PostgreSQL row JSON strings including
duplicates. The Alembic revision table was excluded. The server validated
all 33 world catalog bindings through `world_catalog`. The rehearsal copy
was removed and the original remained at 0039 with 33 worlds.

This rehearsal retained no backup artifact. Before an actual upgrade, take
a fresh backup, verify a restore and check the current bindings again.

## Authenticated commands

The city response exposes `escort_available` from the world's frozen catalog.
All paths below are relative to `/api/v1/worlds/{world_id}`.

| Method and path | Behavior |
|---|---|
| GET `/escorts/permissions` | Latest incoming or outgoing grants and revocations for the caller, up to 50 per page |
| POST `/escorts/permissions` | Owner grants or revokes consent for one convoy mission and provider city |
| GET `/missions/escort-quote` | Provider supplies its army, convoy mission and expected permission ID. The response includes the rendezvous, estimated times, costs and world revision |
| POST `/missions/escort` | Provider confirms risk and submits those identifiers and expected revision. The server recomputes the plan, checks capacity and reserves supplies |

Both writes require CSRF protection and an idempotency key. Retry an uncertain
write with the same key and payload. A renewed grant has a new identity and
requires a new quote. Existing worlds without escort rules remain disabled.

The browser requests `active_only=true` to exclude withdrawn permissions and
completed or recalled convoys before pagination. The default read retains the
latest decision for each pair. A listed permission does not guarantee a legal
meeting. The server checks relations and the physical rendezvous at dispatch.

Two Chrome sessions exercised the Polish and English controls at 390 and
1280 pixels with an internal market train fixture. Losing the dispatch response
triggered automatic recovery with one order and one reservation. Losing both
withdrawal responses required a reload and manual retry. The saved payload and
key matched, and the provider saw the permission disappear.

## Internal status on 2026-12-13

The 0051 test database supports native consent, accepted orders, provisioned
movement, multi-owner field encounters, private reports and commander custody.
For escort-enabled worlds, destination effects run after same-time movement
and field encounters. A pending arrival survives the worker event limit.
The carrier must reach the original turnaround and still qualify for the
operation. Destruction or forced retreat prevents a subsequent unload.

| Destination | Pending state at turnaround | Integration evidence |
|---|---|---|
| Market | Order in transit | `test_escort_rail.py` covers delivery restart, ambush, loot, refund and private replay |
| Field recipient | Pending delivery | `test_escort_courier.py` covers interrupted handover, victory and draw |
| Outpost | Original mission without a recorded outcome | `test_escort_outposts.py` covers founding, supply, upgrade, collection and an interrupted founding convoy |

The three destination scenarios above use explicit source, force and timing
fixtures. Separate tests establish the following boundaries.

* `test_escort_progression.py` uses the internal escort capability, seed 46 and
  an isolated clock. Two ordinary Foundry players build cities, train two
  crawlers and one train, scout each other and commission a railway. The seller's
  train joins its own market crawler first. The buyer's crawler joins them on
  the same tile before delivery. The test checks both quoted reservations,
  actual occupancy, intact steel delivery, one seller payment and physical
  returns. No combat occurs in this scenario.
* A second run in `test_escort_progression.py` uses the same seed and clock
  controls. The buyer researches aeronautics, builds an airfield and trains
  two scout balloons. Both parties scout independently. One balloon reinforces
  the seller while the other meets the seller's ground formation on its food
  delivery. A second reinforcement command for the deployed escort fails with
  `army_not_stationed` despite valid consent and a current revision. The test
  verifies the escort reservation after dispatch retry, physical presence
  during the station window, independent dismissal, delivery of all 1000 milli
  and return of both balloons to their original armies.
* `test_escort_rail.py` exercises two escort armies against a waiting patrol.
  When both qualify, each has its own report and unit loss after rollback and
  concurrent retry. When the external provider has beginner protection, its
  co-located army keeps its unit and cannot read the other parties' reports.
  This combat uses explicit forces, equipment, geometry, discovery and timing.

* `test_escort_paid_combat.py` uses three ordinary accounts on seed 9157.
  In the v29 x1 cases all three play Foundry. At x5 and x10 a Black Oil seller faces
  an Eternal Flame patrol. The buyer plays Foundry at x5 and Iron Rail
  at x10. Each run checks persisted membership and world speed. The
  controlled clock exercises game timestamps without measuring wall time.
  Their cities train eleven troops and scout through player commands.
  The buyer escorts the seller's steel shipment. A waiting patrol can reach
  the carrier before the escort enters that tile. A later departure to a
  different tile meets both defenders. The harness selects the meeting from
  the planned route and controls the clock. Dispatch requires actual sight.
  Each participant can replay its own report. The buyer's refund can be
  claimed once even when its escort misses the encounter.
* Two additional internal alliance scenarios use a Foundry seller, Iron Rail
  buyer and Black Oil interceptor at x1. Current membership blocks combat.
  Leaving immediately before contact permits combat with the carrier while
  the physically present buyer retains beginner protection. See M7_ACCEPTANCE.

Broader faction, speed and recipient combinations, paid combat in other modes,
source selection and operator verification remain open. See PROGRESS.md for
the commands and results.

## Historical consent checkpoint

Source0048 native consent checkpoint (2026-12-11): actual immutable PostgreSQL
owner/provider/convoy-kind/catalog identity, native source/revision/active quota
guards, reusable grant/no-op/revoke/current application services and bounded
participant-only recorded-fact reads now exist. No HTTP/UI/accepted escort order,
paid approach/follow/return or multi-owner field battle is enabled. Real carrier
transactions, legacy/native forgery/current-rights/concurrent quota and retained
permission regressions pass51shared+5final; retained/empty0048 upgrades/checks
pass. Explicit source/force/rail/spawn/contact/clock fixtures, not ordinary paid
escort progression. See final PROGRESS for exact commands/results.

## Consent and physical identity

The convoy owner authorizes a specific provider for its exact convoy mission.
Trade purchase, alliance, supply access and city reinforcement consent do not
substitute for this authorization or transfer control of the carrier/cargo.
The provider controls its separate army and independently carried provisions.
Separate armies of the same city can use matching explicit authorization too.
Neither friendly acceptance nor meeting forfeits protection or initiates war.

`app.diplomacy.escorts` validates immutable owner/provider/world/mission facts,
strict recorded consent, accepted coupon identity, current friendly relation
and actual co-location in half-open physical intervals. A changed/revoked grant,
completed mission, different world/army/account/mission or departed convoy cannot
be substituted. The convoy remains free to move; there is no homing, movement
lock or assumed future route. Due movements settle before same-time admission.
Each defender's current protection/treaty eligibility against a hostile party
must be checked independently before any later multi-owner combat admission.

These are domain inputs, not client request schemas or trusted permission flags.
Native callers must prove actual owned active transport classification, current
grant provenance, armies/catalogs and exact world-event state. A policy decision
without an accepted full identity anchor is never an authorization.

## Release acceptance requirements

1. Immutable world-scoped owner consent and exact accepted escort order facts,
   authenticated application services, current grants/revocation and private
   participant reads. Validate actual carrier provenance and separate ownership.
2. Paid provision/capacity planning, real approach/meeting/follow movement,
   independent speed/supplies/rail authority, missing target and recall/return.
   No forced convoy delay, teleport, client balances or private-route leakage.
3. Actual co-located multi-owner field battle with native encounter/round/party
   facts, separate losses/bonuses/rewards/custody/private reports, conserved cargo
   and escrow, physical aftermath and atomic rollback/restart/concurrent retry.
4. Authenticated PL/EN quote/dispatch/history/recall, actionable stale/uncertain
   errors, paid multi-account/browser/mobile and retained/default/operator gates.

Verify each requirement through native operations in addition to policy tests.
Do not expose an action or declare M6/M7/1.0 complete before they work.

2026-12-12. Internal 0049 stores accepted escort identities and convoy snapshots. Continue with provisioned rendezvous planning, physical following and return, combat and private controls. Keep activation gated. Scout classification in rollback tests proves persistence only.

2026-12-12. Committed internal ground escort reservations against a market train now complete through the world queue, including consent loss and owner recall. This supersedes persistence-only status. Extended following, other modes, combat and public controls still require verification.

2026-12-12. Internal 0051 world interception with a settled escort now resolves and records all three parties. Private API detail and replay verified using a delayed train leg fixture. See PROGRESS for remaining gates.
