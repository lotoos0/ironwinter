# UI-03G · Playable city (city-trial) — pass 4 (+ owner pass 4b)

**Branch:** `codex/ui-01` · **Base reviewed:** `4a4b25d` · **Verified:** pass-4b corrections on `codex/ui-01` (fast-forward; no merge to `main`).

**Store:** `/cursor/stores/bot/ironwinter-ui-03g-2026-12-23/` (not in git).

## Checklist (owner pass 4 + 4b)

1. **Classic paused timer** — **accepted** (unchanged).
2. **Classic parity PL+EN** — **done** · `city-classic-parity.mjs` exit **0**; `sync-art-pack.mjs` copies city sprites/terrain **and** `apps/web/src/art/kit/runtime` into base `b64d3d1` before build; DOM + tolerant `.plot-grid` pixels all variants. Full-page mock pair: `classic-before-1672-pl.png` / `classic-after-1672-pl.png` (same frozen fixture). Both full-page captures measure **1672×3076** px; the only intentional visual diff is test-account email and missing menu/resource icons on the frozen before build (no extra trial-entry height). **Harness + screens.**
3. **Map / shell / badges / level 0** — **accepted** (unchanged).
4. **Small-screen information** — **done** · Removed `display:none` on `.world-line` and `.trial-compact-metrics`; compact wrap via smaller type/spacing. Harness at **390** and **768**: weather (°C), Ludność/Population, Magazyn/Storage visible; `role=alert` stale line on aborted `/city` refetch. Board portion ≥72px visible; limits **500** px (390) / **535** px (768). **Product + harness.**
5. **2 MiB art cap (live vs twelve)** — **done** · Live Nordhafen cold load measured **before** twelve-building reload; `2048×1024` B assert at **every** dpr. **Live 2×:** **786 050** B (`firefox-1920-en`, `firefox-390-pl`, `chromium-390-en`: terrain **517 810** + sprites **268 240**). Twelve-building intercepted reload separate (≤2 MiB). Earlier **2 273 394** B was live + twelve summed in one bucket. **Harness.**
6. **Paused workforce / screenshots** — **accepted**; `after-768-pl.png`, `after-390-en.png`, classic pair **retaken** with UI kit on base build. **Store.**

## Tests (pass 4b)

| Command | Exit |
| --- | ---: |
| `pnpm typecheck` | 0 |
| `pnpm --dir apps/web test` | 0 |
| `pnpm --dir apps/web build:city-trial` | 0 |
| `node tools/ui01/city-classic-parity.mjs` | 0 |
| `node tools/ui01/city-trial.mjs` | 0 |

### Board top with shell (`city-trial.mjs`, scroll 0)

| Width | Board top (px) | Visible board (px) |
| --- | ---: | ---: |
| 390 @2× | 495–497 | 347–349 |
| 768 | 528 | 496 |

### Live cold plate (Nordhafen, before twelve reload)

| Browser / dpr | Live city+terrain (B) |
| --- | ---: |
| 1× (e.g. 1672, 1280, 768) | 413 254–439 042 |
| 2× (1920, 390 PL/EN) | **786 050** |

## UI-03G.1 · Final UX polish (2026-12-24, correction)

**Base:** `a2b1958` on `codex/ui-01` · **Scope:** trial-only visuals (`panelSurface="trial"`); classic `PlotDetails` DOM unchanged. Accepted from first pass: locked heading, cost icons, 1672 layout, 1280 side-by-side map/panel, classic report heights (§2).

1. **390 px** — Restored `a2b1958` phone board (`min-width:800px`, scrollable viewport, `max-height:min(52vh,420px)`, 44 px bar/tabs); removed `430px` / `767px` board-badge shrink blocks. Panel spacing/icons/heading may differ only inside the plot panel.
2. **768–1239** — Stack map → plot panel → queue; full-width map (`min-width:0`, no document horizontal scroll, board ≥700 px). Side-by-side from **1240** (`minmax(700px,1fr)`). Harness probes **1000, 1001, 1070, 1239, 1240, 1319, 1320**.
3. **Badges** — Default 1672-scale label positions (temp ≥`.56rem`); mixed twelve-building fixture at 1280/768 PL+EN (`mixedTwelveCity`); clip vs `.trial-board` at ≤767; pause/damage stay left (no `max-width:42%` right stack).
4. **Form gaps** — `.trial-plot-panel form { gap:8px }` + zero margins on direct children; harness `assertTrialPlotFormGaps` on build/upgrade/repair (1672 PL) and empty build (1280 PL).
5. **Screens** — `city-trial-g1-screens.mjs`: keyboard plot select + panel asserts; `g1-mixed-1280-pl` added; `g1-390-en` uses default Nordhafen fixture (live-like EN phone).
6. **Cleanup** — `PlotCostList` always renders icons (removed `showIcons` prop).

| Command | Exit |
| --- | ---: |
| `pnpm typecheck` / `pnpm --dir apps/web test` | 0 |
| `pnpm --dir apps/web build` / `build:city-trial` | 0 |
| `node tools/ui01/city-trial.mjs` | 0 |
| `node tools/ui01/city-trial-gameplay.mjs` | 0 |
| `node tools/ui01/city-trial-intercept.mjs` | 0 |
| `node tools/ui01/city-classic-parity.mjs` | 0 |

**Board top / width (cold, scroll 0):** 1672 → top **283–333**, width **1057**; 1280 → **315**, **750** (stacked mixed twelve); 768 → **507**, **735**; 390 @2× → **493–495**, board **800** (viewport scroll ~436 px). Probes @1×: 1000→**958**, 1001→**765**, 1070→**831**, 1239→**953**, 1240→**719**, 1319→**781**, 1320→**782** (all `viewOverflow` 0). **Twelve cold plate:** 834 586 B @1×; 786 574 (768); 1 637 512 @2× (390). **Live 2×:** **786 050** B.

**Review PNGs (private):** `/opt/cursor/artifacts/g1-*.png` — ten shots including `g1-mixed-1280-pl` (unique SHA256 each).

## Remaining defects

- Phones/tablets keep full weather/metrics chrome; board tops remain within harness limits (390 ≤500 px, 768 ≤528 px).

## Recommendation

**GO** for UI-03G owner review on `codex/ui-01` (no `main` merge in this pass).