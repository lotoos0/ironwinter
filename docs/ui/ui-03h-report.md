# UI-03H · New city in the real game — closed

**UI-03H** is **closed**. The owner accepted it on **2026-12-25** (GO / ACCEPTED). Reviewed head **`3daee44617105f15cc31d3b9951a2279128421ce`** · last product code commit **`6303964`** · CI [run 51672211387](https://github.com/lotoos0/ironwinter/actions/runs/51672211387) green (web and foundation jobs; backend skipped by the CI scope rules).

**Branch:** `codex/ui-01` · **Stage base:** `031fd2861c14af3749100891d960303bf25fea9d`

Merging to `main`, deployment and **UI-04** each still need a separate owner decision.

## Summary

The isolated city renderer is the **default** city view in the normal web build. Players switch to the **classic** DOM city per account (`localStorage` plus in-memory session fallback). Chunk/render failures show classic with a notice; saved preference stays **modern** until the player chooses classic. Terrain diagnostics ship only in the `city-trial` build output.

**Artwork:** Owner declaration **2026-12-24** — commercial in-game use recorded in `assets/manifest.json`. The Vite **art guard** strips `?url` query suffixes on imports, covers jpg/jpeg/avif/svg in `load` and `generateBundle`, and scans bundled JS/CSS text for static `data:` raster base64 (optional parameters, any casing) and SVG (url-encoded, literal, charset, or `;base64` forms), including quoted CSS `url(…)`. Immediate `${…}` SVG templates in vendor code are skipped; runtime-built URIs are out of scope.

## Migration stages

| Stage | Action | Gate |
| --- | --- | --- |
| 1 | `codex/ui-01` implementation (UI-03H) | **Done**, owner accepted 2026-12-25 |
| 2 | Internal deploy with local art pack | Owner PL/EN 1672/1280/768/390 |
| 3 | Merge to `main` | Separate owner decision |
| 4 | Release candidate without art on disk | Guard passes; art-free playable (intercept harness) |
| 5 | Public **game deployment** | Separate owner authorization (in-game artwork already approved) |

## Rollback

- **Per player:** classic city view toggle (or automatic fallback notice).
- **Everyone:** redeploy previous web artifact; no database change.
- **Triggers:** duplicate/lost commands, inoperable city, crash on supported layouts, unapproved art in a public build, classic fallback broken.

## Tests

| Command | Responses | Proves (among other things) |
| --- | --- | --- |
| `node tools/ui01/city-h03.mjs` | **intercept** (`ui03h-checks`) | Bundle free of diagnostics; default modern view; chunk **retry without `reload`**; no-art **repair + cancel + build + upgrade** (one POST each); polling, storage blocks, keyboard widths |
| `node tools/ui01/city-trial-intercept.mjs` | intercept | Pending/uncertain command idempotency |
| `node tools/ui01/city-classic-parity.mjs` | intercept | Classic DOM parity vs baseline |
| `node tools/ui01/city-trial-diagnostics.mjs` | intercept | Diagnostics only in city-trial dist |
| `node --test tools/art-guard.test.mjs` | — | Art guard positives/negatives |
| `node tools/ui01/city-trial.mjs` | **real API** (iwui02 @8193) | Player behaviour, cold plate bytes |
| `node tools/ui01/city-trial-gameplay.mjs` | **real API** | Construction, cancel, upgrade, survival POST |
| `pnpm typecheck` / `pnpm test` | — | Types and unit tests |

### What ran, and on which commit

All results are from 2026-12-24. The closing change on 2026-12-25 is documentation only, so no test was repeated for it.

- **Real API, normal build:** `city-trial.mjs` and `city-trial-gameplay.mjs` last passed in the completion pass that ended at `995fb44`. Construction, upgrade and cancel are covered there.
- **Intercepted responses only:** repair and cancel without artwork, partial artwork, chunk-load failure and retry, view switching during a pending or uncertain command, older catalog, world without survival, two accounts, blocked storage, and classic parity. None of these was confirmed against a real server.
- **After `995fb44`:** only `city-h03.mjs` (with `ui03h-checks`) was corrected and rerun, at `15f7883`. Product code did not change after `6303964`.
- **Browsers:** Edge, Playwright Chromium, and Firefox for two `city-trial.mjs` cases (1920 px and 390 px). The coordinator also checked the chunk retry in Chrome, with intercepted responses. Safari / WebKit was not run.
- **`city-trial` build:** only start-up and the presence of diagnostics were checked (`city-trial-diagnostics.mjs`, intercepted). The full suite was not run against that build.
- **Backend tests:** not run; the stage changes no backend code.

### Cold transfer (normal build, Nordhafen twelve occupied, real API)

| Scale | twelveCold bytes | Harness id |
| --- | --- | --- |
| 1× | **834 586** | `chromium-1672-pl` |
| 2× | **1 685 524** | `firefox-1920-en` @2× DPR |

## Accepted limitations

Accepted by the owner on **2026-12-25** as MVP limitations and tracked in the [Final UI polish backlog](ui-polish-backlog.md): POL-M01, POL-V04, POL-V05, POL-N01, POL-R01, POL-T01 and POL-T02. None is being fixed in this stage. Details for those found in testing:

- **Safari / WebKit:** not exercised in STANDARD harnesses.
- **Reopening the new view after a load failure:** some browsers may need a page refresh. The retry button worked without a refresh in Chrome and Edge. The harness uses Edge (Playwright `channel: 'msedge'`), not bundled Chromium — Chromium caches a failed dynamic `import()` and does not refetch the Trial chunk on retry without navigation.
- **`city-trial` build:** regression validation is limited to start-up and diagnostics presence.
- **No artwork:** On the map, occupied plots show level and temperature badges; the **building name** is not painted on the schematic lot (name appears in the plot panel and accessible labels).

## Screenshots (private store)

`ironwinter-ui-03h-2026-12-24/` — modern twelve-building, classic with top switch, fallback notice, no-art and no-art build panel (see prior pass descriptions).

## Commits (`codex/ui-01`)

| SHA | Summary |
| --- | --- |
| `8831345` | Asset manifest approval and art guard |
| `19e077c` | New default city view and classic fallback |
| `aadcf4e` | Diagnostics only in `city-trial` |
| `c802a06` | First harness and documentation pass |
| `6b62402` | Art guard gaps + tests |
| `6303964` | City view retry, switch placement, session prefs |
| `7e15136` | Harness + `ui03h-checks` |
| `e156a8b`–`995fb44` | Harness green real API; docs |
| `15f7883` | Chunk retry and no-art checks corrected; migration docs restored |
| `3daee44` | Report wording; head reviewed by the owner |

## Acceptance

**GO / ACCEPTED** by the owner on **2026-12-25**. Merge, deployment, and **UI-04** each need a separate owner decision.
