# Interception source acceptance

Status at 2026-12-10: explicit new-world preview and backed-up local operator rollout verified.
Full M6/M7 and IRONWINTER 1.0 remain incomplete. This audit supplements the
binding scope in M7_ACCEPTANCE.md and does not replace release gates.

## Authored source

`game-data/catalog-v28.json` is `interception-1`, derived from v27 with only the
version and optional interception policy added. Provisional limits retain the
tested 16 active orders and 3600 simulation seconds of waiting after arrival.
Fingerprint: `90197a69882c2a7deb0bc5e488d7364e6d33cd4490ae688346547c974ac757db`.
Source loading is independent of permission to select a world ruleset.
CreateWorld, operator CLI and GM expose this as an explicit preview. Default M5,
retained catalog files and all existing world bindings stay unchanged.

## Evidence and outstanding boundaries

| Requirement | Authoritative evidence | Remaining work |
| --- | --- | --- |
| Native sight, identity, legality and revision validation | Interception policy/native order/dispatch/API tests; stale and uncertain actual browser evidence in PROGRESS.md | Keep cross-world/privacy cases in shared activation regressions. |
| Paid approach, bounded stationary window, expiry and return | Runtime, economy and patrol-supply integration tests | Include authored source in the activation regression. |
| Actual owned field battle, loot, escrow and capture | Combat, custody/release and report replay tests | Preserve city-only recovery separation and immutable historical report evidence. |
| Surviving retreat and draw | Initial-morale/damage-induced retreat tests plus native no-target, round-limit and mutual-annihilation draw settlement, owned replay, cargo and refund retry in test_interception_draw.py | Additional draw reasons use explicit initial combat-profile fixtures; they prove native settlement, not ordinary acquisition or balance of those profiles. |
| Road, air and rail travel | Interceptor-mode and moving-target-mode integration tests, including exact departure misses and frozen rail consent; paid-air and paid-rail tests add normal infrastructure/research/recruitment, native discovery, active observer, real interception/replays and physical completion without grants | Paid cases use scout_balloon/freight_train; iron_zeppelin/armored_train mode tests still use initial forces/stations/tracks. These cases do not establish paid acquisition of every combat aircraft/train. |
| Concurrent commands and workers | Authenticated receipt/revision races, fresh worker process and owner-recall transaction ordering tests | These are bounded transaction cases, not a release load measurement. |
| Ordinary paid three-party convoy | test_interception_progression.py, normal construction/recruitment/scouting, distinct seller/buyer/interceptor; retained paid-world browser inspection | Source-at-creation and isolated clock remain fixtures; this is not an all-UI release E2E. |
| PL/EN UI, mobile and failures | Native dispatch/history, both owned replays, failed-read retry, stale rejection and reload/uncertain original-envelope recovery recorded in PROGRESS.md | Repeat appropriate creation/join checks after actual selector implementation. |
| Source selection and operator activation | Source fingerprint, x1/x5/x10 API/CLI selection, ordinary denial/retry/audit/retained/default regression; full isolated backup restore and0034-to0039upgrade/check preserving50old tables; compiled GM PL/EN developmentx10creation/join/mobile/settled sight verification. Main0039/33worlds, all32older bindings unchanged | Preview acceptance is not full M6/M7/1.0, public launch, release load or complete disaster/crash recovery acceptance. |

Paid road/air/rail mode boundaries now have actual progression evidence with the
unit-specific limitations above. Paid scenarios now request the actual source
through normal selection rather than injecting a catalog. Local operator activation
is verified; it does not authorize public deployment. Reinforcement, escort,
alliances, chat/moderation and remaining M8–M10 are separate required work.
