# UI-02 · Game Shell and Entry

Ready for owner review on codex/ui-01. The owner approved the UI-01.1 Q90 exports, density choices, immediate visible frost and cold artwork limits of 300 KiB at 1× and 380 KiB at 2×. No UI-03 work or public deployment.

## Scope

- [Entry](../../apps/web/src/main.tsx) restores the authenticated session before mounting the signed-out screen. The real login and registration form keeps the existing submission paths, language persistence and session handling. The approved brand, emblem, frosted frame and primary action are used here.
- [Worlds](../../apps/web/src/game/Worlds.tsx) retains medals, pagination and server-specific faction rules. Selecting a new world opens the founding form in place of its list, with focus on the city name. Confirmation and cancellation use the existing command and pending-state rules.
- [Game](../../apps/web/src/game/Game.tsx) hosts the existing screens, account controls, command feedback, retry and role gates. Switching worlds clears the previous report selection. Production and Quests focus existing headings. City, map, research, commanders, market, rail, diplomacy, chat, military, reports, servers and GM keep their existing availability checks. No new inbox or notification counters were inferred.
- [HUD](../../apps/web/src/game/Shell.tsx) moves the original city resource strip into the shared shell. It uses the same account/world query, quantity scale, localized amounts and net hourly rates. The season query is shared with the city. Temperature, weather, faction, clock speed, paused state, catch-up and stale data appear when available. The world picker omits the previous city's HUD.
- [Responsive rules](../../apps/web/src/shell.css) keep one desktop rail. Smaller widths get a collapsible keyboard-accessible menu, a two-row tablet HUD and a horizontally scrollable phone HUD. The city still owns its time, queues, plots, ledger and gameplay controls.
- [Design system](../../apps/web/src/design-system/index.tsx) uses optional local artwork imports and visible labels. Vite emits discrete files so unselected densities and hidden destinations do not inflate initial JS. Original artwork is unchanged. The public checkout requires the [owner asset preparation](ui-011-report.md) for the approved visuals. A separate build without private artwork passed with missing URL warnings.

## Browser evidence

The [journey script](../../tools/ui01/shell.mjs) used a dedicated local Compose project, iwui02, with its own PostgreSQL and Redis, current server source, migrations, worker and game data. Test traffic used the production web build via Vite preview on 127.0.0.1:4188 and a loopback API on port 8193. No mocked responses or game-state grants. The isolated stack was stopped after testing. The regular stack stayed running.

For reproduction, provision a disposable stack with APP_ORIGIN set to http://127.0.0.1:4188. Register operator@ui02.example.com on that stack and assign its role with the local app.admin.bootstrap grant-role command. Supply its password only through the temporary UI02_OPERATOR_PASSWORD environment variable for GM checks. Use create-world to create public worlds Nordhafen (multiplayer-1, ×5), Winterhold (foundation-1, ×1) and Polaris (survival-1, ×10). Run pnpm build and node tools/ui01/shell.mjs from root. The test registers a fresh player and founds two cities. Keep this isolated from production.

Eight journeys passed. Edge Chromium ran 1440×900 PL, 768×1024 PL, 390×844 PL, 1672×941 EN, 1280×720 PL and 320×720 EN. Firefox ran 390×844 EN and 1440×900 EN. Local captures are in output/playwright/ui-02 with engine-width-language and entry, worlds, factions, city, menu or gm suffixes. Only test identities were used.

The suite registered and signed in, checked a no-city lobby, opened medals, selected factions, founded real cities on foundation and v31, previewed a survival faction and cancelled, restored sessions and switched worlds both ways. It matched all eight displayed balances and rates to the city response. All 13 ordinary v31 controls were exercised, including the two nested links. The foundation world showed only Servers and City. No POST occurred during the navigation loop. Keyboard dismissal, an aborted city refresh followed by live recovery, logout, and GM entry in desktop PL and mobile EN passed. No unhandled page errors were recorded.

## Performance

[Per-visit data](ui-02-transfer.csv) use server response body bytes for static assets, excluding headers, document, API and socket traffic. Entry is measured separately in a fresh context. Authenticated runs restore real session cookies and world storage in a fresh cache, then reload for warm measurements. Sampling covers the rendered initial city and loaded HUD images before any menu expansion. Cached HTTP validation can still incur headers.

| Initial view | 1× | 2× | Result |
| --- | ---: | ---: | --- |
| Signed out | 148,564 B | 209,752 B | Within both limits |
| Signed-in desktop | 101,602 B | 147,954 B | Within both limits |
| Signed-in collapsed rail | — | 97,378 B | Within high-density limit |
| Warm authenticated artwork | 0 B | 0 B | All eight repeat views |

Cold authenticated static payloads were 293,639–344,215 bytes including JS and CSS. First contentful paint was 28–70 ms, document load 43–101 ms and the first visible live balance 194–292 ms from navigation. These are individual loopback observations on desktop browsers with emulated devices. They do not predict production network or physical phone performance.

## Gates and open issues

- pnpm test passed 15 tooling tests and 17 web tests. pnpm typecheck, pnpm build and pnpm --dir apps/web build:showcase passed. The eight UI-01 browser regressions passed via node tools/ui01/verify.mjs.
- Vite still warns about large JS chunks, dependency directives and intermediate image-set URLs. The built CSS has no unresolved Vite asset tokens. The preview proxy logged socket resets during rapid navigation and browser teardown. Chat navigation passed. Sustained chat delivery and reconnect testing were outside this check.
- The journeys checked access and selected nested interactions. They did not execute every gameplay command, simulate a mid-session role downgrade or certify screen-reader operation. No new art or per-screen redesign was performed. Rights remain unresolved. Keep images and captures local.
- Roll back this checkpoint by reverting its commit and rebuilding the web client. No database or API rollback is needed. Wait for explicit owner approval before UI-03.
