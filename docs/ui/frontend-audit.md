# UI-00 · Frontend and visual audit

**Decision requested** — Approve a staged visual overhaul that keeps the current React screens and server contracts. Use a layered city with accessible plot controls and retain PixiJS for the map. The largest visual dependency is a city background without baked buildings, labels or controls.

This is a static code and visual reference audit of `83176c7` plus the local reference drop. No runtime usability, browser performance or accessibility certification was performed. [Inventory](asset-inventory.md) contains R1–R17 and all catalog IDs. [Standards](asset-standard.md) and [roadmap](ui-roadmap.md) describe proposals only.

## Architecture and boundaries

- [Entry point](../../apps/web/src/main.tsx) and [package](../../apps/web/package.json) — Vite 6, TypeScript, React 19 StrictMode, TanStack Query 5, i18next and react-i18next. Session restoration chooses the authentication form or Game. Language is persisted separately. Preserve session expiry, registration feedback, logout and query cleanup.
- [Game.tsx](../../apps/web/src/game/Game.tsx) — one browser entry at `/`. The page union drives conditional rendering. These keys are not URL routes. No screen-specific browser history or deep links are implemented here. The selected world ID is stored per email in localStorage. Returning with a saved world selects City. The parent owns report selection, command feedback, focus and city polling every three seconds. Market, Rail and Diplomacy load lazily with Suspense and an error boundary.
- [API adapter](../../apps/web/src/api/client.ts), [generated types](../../apps/web/src/api/schema.d.ts) and [OpenAPI](../../apps/web/openapi.json) — HTTP under `/api/v1`. Reuse the current query keys, role checks and per-world capability flags. No new endpoint is assumed. The UI must remain valid on worlds predating v31.
- [useCommand.ts](../../apps/web/src/game/useCommand.ts) — an in-flight command carries path, body and idempotency key. A per-account sessionStorage envelope supports recovery. Keep the same key, revision, payload and CSRF handling for uncertain results. A remounted panel must not duplicate a purchase or show a success before acknowledgement. Keep the live feedback region reachable behind no overlay.
- [Chat stream](../../apps/web/src/game/useChatLive.ts) invalidates account, world and channel-specific queries. Preserve reconnect behavior, draft isolation and private scope. Art loading must not start another stream or broaden cache keys.
- [style.css](../../apps/web/src/style.css) is a global dark system-font stylesheet with feature-specific grids, panels, controls, procedural art and multiple breakpoints. [Manifest](../../assets/manifest.json) lists foundation-furnace, city-building-marks and map-biome-marks. The supply is currently code-drawn. There is no tracked texture library in the web source.
- [common.tsx](../../apps/web/src/game/common.tsx) provides ErrorNotice, Pagination, gameDate and duration. Reuse these, quantity parsing, FactionEffects, TravelEffects and report label helpers. Extract visual primitives incrementally around working components. Avoid moving command logic into art components.

## Screen matrix

Files below are under [apps/web/src/game](../../apps/web/src/game). Each row is an existing entry surface. Named children are nested workflows. R numbers refer to the [PNG register](asset-inventory.md#png-register).

| State and module | Entry and current responsibilities | Reference and treatment |
| --- | --- | --- |
| Signed out · main.tsx | Session check, login and registration in one form, language and status | No dedicated mockup. Extend the masthead and cold landscape treatment. Keep actual form and errors. |
| worlds · Worlds | Signed in, paged list, join and faction selection, FactionEffects, enter city, season medals | No mockup. Distinguish the world list from the geographic map. |
| city · City | Selected world and city data. Resources, plots, quotes, jobs, repairs, ledger, Survival, FactionEffects, Quests and Standings | R2 primary scene, R4 detail. Quests and rankings need their own panel layouts. |
| research · Research | research_available. Branch filter, technology cards, prerequisites, active jobs and actions | R1 graph, selected node inspector and queue. Keep a linear alternative. |
| commanders · Commanders | commanders_available. Candidates, OfficerCard, roster, assignments, skills, equipment, TravelEffects and Captivity | R7 roster, portrait inspector and equipment slots. No named character bindings supplied. |
| market · Market | market_available. NewOffer, BuyOffer, quotes, contracts, dispatch, settlement and claims | R3 market table and logistics detail. Keep recipient, currency, risk and refund information visible. |
| rail · Rail | rail_available. Network, access, construction, repair, work history | R3 transport language and R5 track overlays. Preserve the independent Rail workflow. |
| diplomacy · Diplomacy | diplomacy_available. Relations, protection, CityAttacks, Interceptions, Escorts, Reinforcements, ReinforcementDispatch and Alliances with AllianceIntel, AllianceRail and Treasury | No full mockup. Use R6 list/detail hierarchy. Keep political, supply, transit and deployment permissions separate. |
| chat · Chat | alliance_available and successful city read. Scoped channels, messages and reports | No mockup. Provide separate channel and recipient context, moderation feedback and unread treatment only where supported. |
| map · WorldMap | exploration_available. MapCanvas, ScoutDispatch, Missions, FieldSupply, FriendlySupply, Raids, BossRewards, OutpostFounding and Outposts | R5. Keep travel costs, visibility, selected tile and asynchronous missions in HTML. |
| military · Military | military_available. MilitaryContent, ArmyCard, recruitment, formation and transfers | R6 roster, composition and orders. Keep mission-specific actions in the correct context. |
| reports · Reports | military_available and world ID. ReportDetail, RoundDetails, CoalitionReport, private replay and effects | No full mockup. Reuse R6 formation language with readable rounds and participant visibility. |
| admin · Admin | Admin role. World creation and seasonal rollover, audit, worker health, event lag, Moderation, development-only clock, grants and Skirmish | No mockup. Distinct operator treatment, target world and reason before actions. Preserve development restrictions. |

### Navigation reconciliation

R2 shows ten left-rail concepts. Use the existing eight direct matches documented in the inventory. Production can focus the city's existing economic controls. Quests can focus the current eligible season section. Alliance opens the appropriate Diplomacy context. Keep Worlds, Rail, Chat and role-gated GM reachable even though the mockup omits them. Preserve the language switch, account and logout. The city footer may provide shortcuts only where a current action exists. Settings, inbox, premium stars, sample buffs and arbitrary queue slots have no implied new behavior.

## Rendering recommendations

### City · HTML controls over a layered scene

[Server city creation](../../apps/server/app/cities/service.py) creates 12 numbered plots. Zero holds the generator and one starts as the command center. Rings cover 0–3, 4–7 and 8–11. The server returns unlocked state. [City.tsx](../../apps/web/src/game/City.tsx) displays one-based numbers, maps plots to buttons and already handles selection, costs, insufficient resources, research gates, blocked commands, repair and cancellation.

1. Prepare an original cleared snow and street plate aligned to R2. Keep the generator and skyline separable. Treat extra city density as scenery without hit targets. No baked current level, rail destination, progress, people or economy values.
2. Author twelve normalized foot anchors and ground hit polygons in one local coordinate system. Anchor the generator centrally without changing its ring. Resolve art by building ID and plot state. Order by ground Y with plot number as the stable tie breaker. Crop and scale around the foot, not the smoke plume.
3. Render a background image, decorative transparent building layers and an SVG ring/heat overlay. Use real HTML plot buttons with visible focus and localized accessible descriptions. Keep the DOM order by plot number. Tall sprites must not steal clicks from neighbors. A compact list provides the same selection when art is unavailable.
4. Keep one selected plot shared with the inspector. Use the R4 split layout for level changes, current and prospective effects where supplied, prerequisite explanations, costs and server-authorized actions. On narrow screens use a sheet with focus return. Respect reduced motion. Do not rely on canvas for controls.
5. Prefer this bounded DOM composition for twelve plots. Profile before adding a second GPU canvas. If effects require Pixi later, retain the same anchors and DOM interaction layer.

### World map · evolve the existing renderer

[WorldMap.tsx](../../apps/web/src/game/WorldMap.tsx) requests a 16-tile square by default with 8/16/32 zoom levels, a 15-second refresh and a native tile selector. The v31 catalog defines 256×256 tiles, 32-tile regions and 1,000 m per tile. [MapCanvas.tsx](../../apps/web/src/game/MapCanvas.tsx) creates a 768-square Pixi 8 WebGL view, caps device resolution at 2, disables automatic rendering and redraws graphics on changes. It clears and destroys stage children, uses square-cell pointer math and supplies a fallback notice.

- Keep world coordinates and bounded requests. First texture the existing orthogonal cells. For the R5 oblique look use a camera transform only after inverse picking, edge clamping and drag tests. Replace both cell selection and pan math together. Never derive distances from painted roads. A scale bar must follow world units and zoom.
- Separate terrain, known features, authorized route geometry, visibility, labels and selection. Use fog before drawing undisclosed data. Explored cells retain only returned observations. No hidden camp, route or owner may leak through cache, minimap, tooltip, accessibility text or texture requests.
- Reuse terrain sprites in the visible window, pool markers and update selection separately. Avoid reloading atlases on each refresh. Keep render-on-change and release resources on account/world changes and unmount. Test StrictMode re-entry, context loss and denied texture requests.
- Retain the native selector, zoom, recenter, pan and inspector even if WebGL fails. Keep text and forms in React. The Caddy policy permits same-origin scripts and assets. Preserve the existing Pixi CSP bootstrap without weakening [Caddyfile](../../infrastructure/Caddyfile).

## Decisions before implementation

Resolve the generator, power plant and headquarters identities, authorize the asset rights workflow, and approve the city and map rendering split. The [roadmap](ui-roadmap.md) defines verification order. No change to the client or server is included in UI-00.
