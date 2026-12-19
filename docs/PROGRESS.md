# IRONWINTER implementation status

## Resume here

IRONWINTER 1.0 is multiplayer-only. Retain lone-player PvE on multiplayer servers, independent x1/x5/x10 clocks and isolated audited development controls. Solo and full AI civilizations are in [POST_RELEASE.md](POST_RELEASE.md). See [ROADMAP.md](ROADMAP.md) and [DEFINITION_OF_DONE.md](DEFINITION_OF_DONE.md) for all gates.

The [complete historical log through c7c3a8a](PROGRESS_ARCHIVE.md) preserves commands, failures, fixes and earlier acceptance evidence. Search by milestone, file or feature when needed. Historical in-progress handles and old rollout instructions are records of past sessions. Verify current Git state, test processes, schema and world bindings before relying on them.

## Release status

| Stage | Verified progress | Open work |
| --- | --- | --- |
| M0–M5 | Local acceptance through civic-progression-1 | Release-wide balance, regression and browser coverage |
| M6–M7 | Trade, transport, combat, interception, development support/escort, alliance systems, chat and moderation | Integrated catalog and operator activation, broader multiplayer combinations and browser acceptance |
| M8 | Seeded GM scenarios, manual clocks, grant isolation, lone-player paid PvE across four factions and three speeds | Full GM and multiplayer acceptance |
| M9 | Development seasons, quests, objectives, standings, archives, medals and successor API scenarios | Browser journeys, balance and release activation |
| M10 | Worker monitoring, crash drills, restore, runtime dependency audits and load probes | Repeatable capacity, full E2E, security, accessibility, assets and operational release gates |

The last documented main rollout was 0039 with 33 worlds. Isolated verification reached 0064. Preserve catalog bindings and defaults. Public deployment requires separate authorization.

## Current work

- [TESTING.md](TESTING.md) documents the isolated capacity probe. Run against disposable data only. [OPERATIONS.md](OPERATIONS.md) covers backup and restore.
- One x1 world with 500 members and 20 active clients met both targets once (city p95 158.1ms, ledger 10.9ms, peak sampled lag 2.888s). Earlier trials exceeded 10s lag. The worker skipped up to eight consecutive visits under contention. The earlier snapshot experiment regressed and was reverted.
- The previous five-world database retained 100 members and four completed builds per world. Its ephemeral runner output was unavailable after Docker restarted. Latencies for that trial are unknown.
- The current probe adds optional map reads to construction, city and ledger traffic. Verify per-world settlement, sampled lag, CPU, memory and read latency. Continue investigating lock contention and remaining release gates.

## Verification log

- Archived the prior log byte-for-byte, verified by file hash. Keep this checkpoint concise. Record the command, outcome, relevant files, blockers and next action after each milestone.
