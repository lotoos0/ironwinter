# Approved decisions (49 original decisions, amended below)

## Approved scope change — Multiplayer First — 2026-11-26

The project owner explicitly approved multiplayer-only IRONWINTER 1.0. This supersedes the Solo portions of original I.6, III.6 and V.3, plus all earlier 1.0 Solo requirements and acceptance gates. All other approved decisions remain binding.

- Deferred to v1.1+: player-created private Solo worlds; full AI civilizations/opponents and AI diplomacy/economy/trade/expansion; player-controlled pause/dynamic speed changes; Solo interfaces/configuration. These belong in POST_RELEASE.md, outside the 1.0 Definition of Done.
- Preserved: complete multiplayer, independent world clocks/isolation, server-configured x1/x5/x10, deterministic simulation, dynamic NPC camps/raids/expeditions, PvE/events, all economy/survival/military/RPG/research/logistics/diplomacy/season systems, and full GM panel. One human on a server must be able to play/test through PvE; this does not require Solo or civilization AI.
- Development/test worlds support administrator-only audited time acceleration, resource generation and scenario setup. These are operator tools, never player controls or a source of production-world power. Ordinary world speed is fixed by server configuration.
- Architecture: simulation is input-independent; API/worker/GM use reusable authenticated, authorized, validated transactional services. Future AI may call those services; no unused AI frameworks or speculative infrastructure will be implemented now.
- Roadmap: retain M0; continue M1 with administrator-created multiplayer worlds and early GM test tools. Replace former M8 Solo with multiplayer/PvE hardening and GM scenarios. M9 depends on that gate, not Solo. Release acceptance excludes deferred Solo/AI work.
- Review: verified M0 has no Solo implementation. Uncommitted M1 drafts contained player-created private worlds/owner visibility; remove those semantics before acceptance. Retain clocks, catalog snapshots, city services, ledger, idempotency, durable jobs and worker. Preserve migration compatibility with the draft M1 migration already executed in the isolated test DB via a follow-up migration, without resetting/deleting data.

## Original decision record (historical; amended above where stated)
## I
1. Seasons 90–180 days. 2. World speed x1/x5/x10. 3. Automatic battles with detailed reports. 4. Central generator and designated building plots. 5. Main city plus specialized outposts. 6. Multiplayer and private solo worlds. 7. Medium survival severity. 8. Modern strategic 2D interface. 9. Public free game.
## II
1. Hybrid seasonal victory. 2. Four asymmetric starting factions. 3. RPG commanders with levels, skills, gear and rarity. 4. Round combat with counters, terrain, weather and commanders. 5. PvP looting, unit losses and building damage. 6. Dynamic NPC camps, expeditions and raids. 7. Offer market and physical delivery. 8. Parallel queues constrained by buildings and workforce. 9. Production chains. 10. PL/EN i18n.
## III
1. Automatic workforce allocation with manual sector priorities. 2. Regional moving weather fronts. 3. Basic city resources and richer map deposits. 4. Outpost limit grows with city. 5. Automatic emergency priorities and reserves. 6. Solo AI opponents with full economy.
## IV
1. Hundreds/thousands of units. 2. Commanders wounded/captured, never permanently killed. 3. Random candidates plus special commanders. 4. Gear from loot, crafting and seasonal rewards. 5. Continuous army supply consumption and replenishment. 6. Fog of War. 7. Beginner protection, loot limits and recovery protection. 8. Shared research plus faction-specific technologies.
## V
1. Cross-faction alliances. 2. Global, regional, alliance and private chat. 3. Solo pause and speed changes. 4. Convoy interception with diplomatic consequences. 5. Tutorial, daily, weekly and seasonal quests. 6. Free game, optional future cosmetics only. 7. Desktop first, responsive mobile. 8. Technical UI with atmospheric illustrations.
## VI
1. Python/FastAPI + React/TypeScript stack. 2. Docker Compose on Proxmox homelab. 3. AI and licensed open assets. 4. Email/password, future OAuth. 5. Full Game Master panel. 6. Autonomous milestones with tests. 7. English code/docs. 8. Markdown package plus master and agent instructions.
## Provisional engineering decisions
120-day default; public season calendar independent of simulation speed; solo season advances in simulation time. Main city cannot be permanently captured. Seasonal power resets; account cosmetics/history persist. Seasonal gear rewards are cosmetic or usable only within the current season. All numbers and content names below require playtesting. Record changes here with rationale and migration impact.

## Implementation decisions — 2026-11-26
- M0 is a local-only authentication foundation. Registration accepts an address without enumeration; verification/reset and account lifecycle controls are still release requirements. No public-world access is permitted by this foundation. Migration impact: initial accounts/sessions schema only.
- Browser sessions use hashed opaque tokens stored server-side, seven-day expiry, HttpOnly SameSite=Strict cookies, strict configured Origin for commands, and per-session CSRF for logout. Login replaces the current browser session; session resumption rotates the CSRF secret. Production cookies default to Secure; explicit local configuration permits HTTP on loopback.
- M0 original furnace artwork is CSS geometry, recorded in assets/manifest.json. Atmospheric raster assets are not needed for foundation acceptance; complete licensed artwork remains M10 work.
- M1 supersedes the M0 CSRF-on-resumption rule: CSRF is deterministically derived from the random opaque session token and remains stable for that session, so concurrent tabs cannot invalidate each other's commands. It rotates with login/session rotation. Only its hash is stored; pre-M1 sessions upgrade once on resumption. No schema migration or password/token disclosure is required.
- M1 construction baseline: six versioned starter structures, two parallel jobs per Command Center level, five workers reserved per job after operating workforce; plots 9–10 unlock at Command Center 2 and 11–12 at level 3. Costs use half-up integer scaling, and cancellation refunds floor 75% to milli-units, limited by free storage. Numerical defaults remain provisional; complete production/survival begins in M2 and the full catalog remains required by M10.
- M1 client retries use the same UUID idempotency key and exact request body. Unconfirmed orders are kept per account in sessionStorage and block additional orders in that browser tab until the original is retried/confirmed; no session cookie or CSRF secret is persisted there. Quantities accept PL/EN decimal separators and at most three fractional digits, parsed directly into integer milli-units.
