# IRONWINTER 1.0 Definition of Done

Multiplayer first under the owner's approved 2026-11-26 decision. Every preserved approved decision/specification remains required except explicitly deferred Solo/full-civilization-AI features.

- Functional accounts/server join, city/economy/survival, exploration/fog, military/combat/reports, commanders/gear, factions/research, supplies/physical trade/convoys, alliances/diplomacy/chat/moderation, quests/events/objectives, rankings and seasonal finalization/reset.
- Dynamic NPC camps, raids, expeditions and PvE/events support meaningful progression/testing with only one human on a multiplayer server; no AI civilizations required.
- Independent persisted clocks/world isolation; server-configured x1/x5/x10; deterministic fixed-point simulation; durable jobs/catch-up/crash recovery; immutable per-world content; transactional server-authoritative commands/idempotency.
- Full least-privilege audited GM panel and development-only acceleration, resource generation and scenario setup. Normal players cannot use GM controls. Development power cannot cross into production worlds/rankings.
- Full functional catalog, coherent original/licensed assets/manifest, complete PL/EN, responsive accessible UI, real controls and actionable states/errors.
- All TESTING.md gates executed successfully: unit/property/integration/E2E, real PostgreSQL/Redis concurrency/retry/isolation, multi-account and lone-player PvE season, security/load measurements, monitoring, restore/crash drills and reproducible deployment docs. No unresolved critical/high security defect.
- Excluded from 1.0: player-created private Solo worlds; full civilization AI or AI diplomacy/economy/trade/expansion; player pause/dynamic speed; Solo UI/configuration. See POST_RELEASE.md for v1.1+.
- Public launch requires separate operator approval; successful release gates do not authorize exposure.
