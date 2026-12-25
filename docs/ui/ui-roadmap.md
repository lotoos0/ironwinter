# IRONWINTER · UI and graphics roadmap

**Terrain v2 and [UI-03D](ui-03d-report.md) have visual and technical acceptance.** [UI-03E](ui-03e-report.md) received owner visual approval for the isolated trial, including its road network, foundation snow blending, contact shadows and heating-ring overlays. **[UI-03F](ui-03f-report.md) is closed** in the city-trial renderer (road ends, loop wear, foundation selection); **owner visual approval was recorded on 2026-12-23**, with its known limitations accepted. **[UI-03G](ui-03g-report.md) (including G.1) is closed** — the owner accepted playable city data and commands in the trial on **2026-12-24** (map-first layout with shell retained, shared plot/queue logic, classic-screen DOM+pixel parity, real API + intercepted proof). Accepted polish limitations live in the [Final UI polish backlog](ui-polish-backlog.md). The new city is the default view on `codex/ui-01` (UI-03H, below); merge and deployment are not authorized. Gameplay, pricing, catalog defaults, permissions, time, map scale and command semantics remain unchanged.

[Frontend and screen audit](frontend-audit.md) · [Asset and reference register](asset-inventory.md) · [Asset standard](asset-standard.md)

## Target composition

R2 establishes the visual hierarchy. The city or operational task occupies most of the viewport. A dark metal masthead groups identity and live resources. A narrow left rail gives the current location a warm lit edge. Gold is reserved for selected items and primary actions. The central region uses cool snow, distant industrial silhouettes and warm local light. A contextual inspector and bottom activity strip show what the player can do next. R4 shows how to move from the overview to one decision. R1, R3, R6 and R7 reuse that structure for denser operational screens. R5 prioritizes the landscape.

Use the reference images as art direction. No screenshot-backed controls, fixed Polish text, imaginary currencies, ornamental buttons or new action types. Match visual weight and spacing at the original desktop proportions, then redistribute the same functions on smaller screens. Reference images supply no complete mobile layouts.

## Delivery sequence

| Phase | Inputs and work | Exit criteria |
| --- | --- | --- |
| UI-00 · Audit | Review R1–R17, the SVGs and the ZIP. Inventory the current client, all catalog IDs and gaps | Four documents reviewed. Owner approves next phase and resolves or defers art decisions below |
| UI-01 · Baseline and assets | Record current PL/EN journeys, API action matrix, viewport captures and bundle sizes. Establish tokens, typography, focus, panels, icon registry and provenance validation. Review the eight R8 cuts and ten navigation drafts | Approved assets trace to a source. Current screens work with art unavailable. Contrast, Polish glyphs, tabular figures and CSP verified |
| UI-02 · Shell and entry | Use the shared R2/R5 masthead and rail. Cover authentication, world selection, factions, medals, account, logout, role-specific destinations, live feedback and resource rates | Every current page and nested task remains reachable on a compatible world. Verify signed out, no city, older catalog, v31, ordinary player and operator. Navigation cannot replay a command |
| UI-03 · City and buildings | R2 and R4. Approve a clean city plate and twelve anchors. Use the 24 mapped designs. Compose HUD, heat, plot controls, survival settings, ledger, queues, repair and detail sheet | Every plot selects the correct server number, including locked and empty plots. All 24 building identities have reviewed treatments. Build, upgrade, repair, cancel, insufficient stock and stalled work match baseline |
| UI-04 · Interactive map | R5. Prepare six terrain families, known features, fog, marker overlays and selection. Retain the native tile picker, pan, zoom and existing mission panels | Hit tests round-trip at all zoom levels and edges. Verify unseen and explored privacy, scouting, NPCs, raids, bosses, outposts, supply and renderer failure |
| UI-05 · Armies and commanders | R6/R7. Shared roster, detail, deployment and status components. Cover recruitment, transfers, equipment, skills, captivity, mission status and reports | All 29 unit IDs and faction restrictions remain distinct. Verify actual quote, confirmation, travel, supply, returns, participant-only reports, coalition rounds and replay |
| UI-06 · Research | R1. Six branch filters, accessible node graph, selected technology requirements and queue. Separate node art from status | All 40 technologies accounted for. Test faction-specific research, missing prerequisites, paused work, exact costs, completed states and linear keyboard access |
| UI-07 · Market and logistics | R3. Market list, selected order, transport choices, rail network, permissions, dispatch, delivery and claim history | Two accounts complete a real shipment. Verify partial delivery, recall, failed quote recovery, escrow conservation, rail disruption, escorts and interception without duplicate actions |
| UI-08 · Society, seasons and GM | Apply the established shell to Diplomacy, Alliances, Treasury, shared intel, Chat, moderation, quests, standings, rollover and operator tools. Use R6 list/detail density and R4 confirmation hierarchy | Verify recipient and channel privacy, revocation, protected targets, archived rankings, fresh successor, ordinary-user denial and isolated development commands |
| UI-09 · Release integration | Reconcile all art and screen states, responsive layouts, performance and provenance with the M10 release checklist | No blocked task, unauthorized disclosure, unlicensed export, duplicate command or unresolved critical visual regression. Document measurements and failures. Deployment remains separately authorized |

The [Final UI polish backlog](ui-polish-backlog.md) tracks owner-accepted trial limitations; UI-09 may absorb them there or in a separately approved polish pass.

**[UI-03H](ui-03h-report.md)** is **closed**, accepted by the owner on **2026-12-25**. It integrates the new city as the default normal-build view with classic fallback. Accepted limitations are in the [Final UI polish backlog](ui-polish-backlog.md). Merge to `main`, deployment and UI-04 each need a separate owner decision.

UI-01 precedes shell work. UI-02 precedes screen migration. Source preparation for city and map can proceed independently after approval. Reuse city and map selection patterns before adding military and logistics overlays. Keep the current interactive screen available during migration until its replacement passes the same journeys. Avoid a simultaneous rewrite of state management, routing and rendering.

## Verification matrix for every phase

- **Reference comparison.** Record the same task and selected state before and after each change. Compare desktop composition near 1672×941, compact desktop 1280×720, tablet 768×1024 and phone 390×844, with a 320 px narrow-width check. Include PL and EN, large balances, long player names and translated errors. Capture no credentials or private player records.
- **Interaction.** Keyboard-only operation, visible focus, meaningful labels, no color-only meaning, accessible tables, 200% zoom, touch targets, reduced motion and focus restoration. On phones use a dismissible rail, compact status summary with all resources accessible and one inspector sheet at a time. Avoid page-wide horizontal scroll. Let large data tables scroll locally.
- **State and authority.** Exercise first load, empty, stale refresh, offline, timeout, exact retry, success, rejection, insufficient resources, cooldown, completed state, world switch and role loss. Check the original API request, authorization, revision and idempotency behavior. An asset error must never hide recovery actions.
- **Performance.** Compare network transfer, decoded textures, map interaction latency, long tasks and memory after repeated navigation against UI-01. Run production builds with existing CSP, WebGL unavailable and a lost graphics context. Use the provisional [delivery budgets](asset-standard.md#proposed-delivery-gates).
- **Evidence.** Run affected web tests, typecheck and production build. Run existing backend regressions for any changed integration. Log screenshots, measurements, tested worlds, unresolved defects and rollback instructions in the phase checkpoint.

## Decisions for the owner

1. R14 is the generator and R17 is the command center. R19 supplies the separate power plant.
2. Confirm rights and source availability for the standalone art, brand, typography and portraits. Approve production sourcing for the cleared city plate, terrain and icon families. No new artwork is requested or generated in this phase.
3. The layered DOM city and incremental Pixi map approaches are approved. Production and Quests remain links to existing functionality. Rail, Chat, Worlds and GM retain dedicated access.
4. Owner visual approval for UI-03E is recorded. Confirm distribution rights and recheck the 2 MiB limit at production integration. Full city migration requires separate approval.
