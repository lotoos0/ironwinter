# UI-03H · New city in the real game (completion pass)

**Branch:** `codex/ui-01` · **Owner base:** `c802a06dafbbb39b5741997d48dfeb54d23797a9` · **Verified remote head:** see **Commits** table (latest on `origin/codex/ui-01`)

## Summary

The isolated city renderer remains the **default** city view in the normal web build. Players switch to the **classic** DOM city per account (`localStorage` plus in-memory session fallback). Chunk/render failures show classic with a notice; saved preference stays **modern** until the player chooses classic. Terrain diagnostics ship only in the `city-trial` build output.

**Artwork:** Owner declaration **2026-12-24** — commercial in-game use recorded in `assets/manifest.json`. The Vite **art guard** now strips `?url` query suffixes on imports, covers jpg/jpeg/avif/svg in `load` and `generateBundle`, and scans JS/CSS chunks for `data:` image payloads (with a benign allowlist for the Pixi 1×1 placeholder).

## Migration stage 5

Public **game deployment** needs separate owner authorization. In-game artwork is already approved; stage 5 is not a second artwork sign-off.

## Completion-pass fixes (product)

| Item | Change |
| --- | --- |
| Art guard gaps | `?url` ids, unregistered svg, jpeg/avif assets, non-base64 CSS/svg data URIs, inlined JS data URIs |
| Lazy retry | New `lazy()` instance per retry; error boundary offers reload only when no pending/uncertain command |
| Classic switch | Toggle **above** `City`; fallback notice + retry button beside it |
| city-trial `close` | `trialClassic` state shows real `City` in city-trial build |
| Blocked storage | `sessionPrefs` map in `cityViewPreference.ts` |
| Docs / backlog | Deployment wording; POL-V04 cost-row backlog entry |

## `city-trial.mjs` — trial-build-only checks

When `IRONWINTER_CITY_TRIAL_BUILD=1`, the harness still runs **only**:

- `enterStudy` and diagnostic view modes (clean, registration, buildings-only, terrain plate v1/v2)
- `compare()` layer baseline toggles and study screenshots
- Diagnostic rings / roads / procedural fallback toggles
- Study arrangement sweeps (`batch1`, `batch2`, per-building ×10)
- `ringsCompositions` across study batches
- `enterLive` radio and study-browsing POST guard
- Per-plot study screenshots (`aside [data-building=…]`)

The **normal** build now runs shared interactive checks (ground/approaches/selection, 390px jump, plot hit-test, live API plot imagery, classic switch parity) without diagnostics.

**Harness fix:** `ensureModernCityView` before `.trial-playable` so classic preference from `switchToClassicCity` does not strand later opens on classic.

## Tests (completion pass)

| Command | API | Result (2026-12-24 pass) |
| --- | --- | --- |
| `pnpm typecheck` | — | pass |
| `node --test tools/art-guard.test.mjs` | — | 6/6 pass |
| `node tools/ui01/city-trial-diagnostics.mjs` | intercept | pass |
| `node tools/ui01/city-h03.mjs` | intercept (+ extended `ui03h-checks`) | **pass** |
| `node tools/ui01/city-classic-parity.mjs` | intercept | **pass** |
| `node tools/ui01/city-trial.mjs` | **real API** (127.0.0.1:8193) | **pass** |
| `node tools/ui01/city-trial-gameplay.mjs` | **real API** | **pass** |
| `node tools/ui01/city-trial-intercept.mjs` | intercept | pass |
| `pnpm test` / `pnpm typecheck` | — | pass |

**Verified remote head:** `cfae4503e6d1ba93a7cb68ca236d2bad7ee1697e` on `origin/codex/ui-01`.

### Cold transfer (normal build, Nordhafen **twelve occupied** plots, real API)

| Scale | twelveCold bytes | Harness id |
| --- | --- | --- |
| **1×** | **834 586** | `chromium-1672-pl` |
| **2×** | **1 685 524** | `firefox-1920-en` @2× DPR |

## Screenshots (private store)

Folder: `ironwinter-ui-03h-2026-12-24/` on store `store-ef267cd9-e4c8-4e9d-8f36-621b02259831`.

| File | Honest description |
| --- | --- |
| `modern-twelve-1672-pl.png` | Normal build, twelve occupied plots, full terrain/sprites; classic switch top-right of city column |
| `classic-1672-pl.png` | Classic city after explicit switch; **“Nowy widok miasta”** at **top** of workspace (above faction/survival), long classic page |
| `fallback-notice-1672-pl.png` | Intercepted chunk failure: Polish fallback notice + **“Nowy widok miasta”** above classic survival/districts |
| `no-art-1672-pl.png` | No sprite/terrain dirs: schematic diamonds, dotted rings, procedural paths; playable |
| `no-art-build-panel-1672-pl.png` | Same build with plot 3 selected; construction form and costs without icons |
| `no-art-390-pl.png` | *(present in folder)* narrow viewport no-art schematic |
| Superseded | `classic-switch-1672-pl.png` **not** recaptured in this pass |

## Commits (completion pass)

| SHA | Summary |
| --- | --- |
| `6b62402` | Art guard gaps + tests |
| `6303964` | City view retry, switch placement, session prefs, city-trial classic |
| `7e15136` | Harness defaults + `ui03h-checks` |
| `e156a8b`–`d40585f` | Harness iteration to green real-API `city-trial.mjs` |

## Recommendation

Pending owner visual sign-off on this completion pass. STANDARD harnesses above are green on `codex/ui-01` at `d40585f`. Merge, deployment, and **UI-04** each need a separate owner decision.