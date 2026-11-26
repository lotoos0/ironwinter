# Milestones — multiplayer-first 1.0

Every milestone delivers real UI + domain + persistence + tests; update PROGRESS.md with actual evidence. Dependencies accumulate in order. Add cross-cutting security/admin functionality when first needed. M0–M3 are verified locally; continue M4 without restarting. See PROGRESS.md for exact results and remaining release gates.

- M0 Foundation: repository, Compose, migrations, CI, auth skeleton, design/i18n, health. Gate: clean startup and equivalent local CI checks. Verified locally.
- M1 Playable multiplayer city: registration, administrator-created multiplayer/development worlds, player join, starter city, ledger, plots/upgrades, independent fixed-speed clocks and durable jobs; minimal audited GM test setup. Gates: restart, concurrent spend/idempotency, two-account isolation, non-admin rejection of world creation/time/resource controls. Depends M0.
- M2 Survival: recipes, workers, heat rings, regional weather, emergency automation. Gates: offline depletion/recovery and deterministic x1/x5/x10 integration. Depends M1. Verified locally; immutable old worlds retained, new worlds default to survival.
- M3 Military: recruit, army stacks, deterministic combat/reports. Gates: seeded replay and conservation. Depends M2. Verified locally: recruitment/armies, atomic development battles/casualties/building damage, immutable private reports, exact replay and responsive PL/EN UI. New worlds default to military-1; existing snapshots remain unchanged. Travel/NPC encounters arrive in M4; protected player hostility remains M7.
- M4 Exploration/PvE: procedural map, fog, missions, outposts, dynamic NPC camps/expeditions/raids. Gates: visibility/travel, NPC lifecycle and useful lone-player PvE progression. Depends M3.
- M5 RPG: commanders, capture/recovery, gear/crafting, factions and research DAG. Gates: assignment/unlocks. Depends M4.
- M6 Logistics: continuous supplies, physical convoys, market escrow, rail/air, interception. Gates: partial loss/retry and conserved settlement. Depends M5.
- M7 Multiplayer society: PvP protections, alliances, diplomacy, chat/moderation. Gates: two-account E2E, authorization/visibility/protection. Foundational isolation must already exist at M1. Depends M6.
- M8 Multiplayer/PvE hardening and GM scenarios (replaces Solo): multi-account interactions, lone-player PvE progression, reproducible audited development scenarios/acceleration/resource setup, world isolation and restart hardening. Gates: no player world/time/resource controls; no development power/ranking crossover; deterministic scenario outcomes. Depends M7.
- M9 Seasons: quests, events, strategic objectives, scoring, finalization/reset. Gates: accelerated complete multiplayer season plus lone-player PvE/quest path. Depends M8; no Solo or civilization-AI dependency.
- M10 Release: full functional catalog, coherent licensed assets, full GM panel, responsive PL/EN UI, monitoring, backup/restore, load/security tests, deployment guide. Gates: every TESTING.md and DEFINITION_OF_DONE.md requirement verified with measured evidence. Depends M9. No public launch without operator approval.

M1 is not final delivery. Full 1.0 remains the objective; only explicitly approved Solo/full-civilization-AI work is deferred. POST_RELEASE.md tracks v1.1+. Do not implement that backlog prematurely or treat it as an unfinished 1.0 gate.
