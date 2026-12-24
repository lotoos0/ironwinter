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

## UI-03G.1 · Final UX polish (2026-12-24, label correction)

**Base:** `a2b1958` on `codex/ui-01` · Panel/icons/forms/layout/390 scroll accepted from `ab3ee37`; this pass is **map status labels + harness only**.

1. **≥1320 px** — Restored `a2b1958` badge/pin/progress positions; play grid `minmax(0,1fr) clamp(240px,20vw,320px)`; plot pin `top:88%`. Minor plot-1 damage wrap (`top:24%`, `max-width:48%`) when text meets level badge.
2. **&lt;1320 px** — `trial-badge-status` single slot centred above building (`width:max-content`, no ellipsis); level/temp/pin unchanged; progress thinned at `top:83%` when present. PL damage shifted `left:40%` to clear level.
3. **Mixed fixture** — Two queue jobs max (paused barracks + L0 coal mine) + one damaged CC; overlap at **1672/1280/768/390** PL+EN.
4. **Harness** — Per-badge `scrollWidth`/`scrollHeight` vs box; `Range` text-in-box; overlap uses text rects (skips multi-rect same element). **Verified:** checks fail on `3b6d33a` CSS (`badge text wider/outside box` on damage/pause).
5. **Screens** — Retaken `g1-*` plus `g1-mixed-1672-pl`, `g1-mixed-768-pl` (queue **2/2**).

| Command | Exit |
| --- | ---: |
| `pnpm typecheck` / `pnpm --dir apps/web test` | 0 |
| `pnpm --dir apps/web build` / `build:city-trial` | 0 |
| `node tools/ui01/city-trial.mjs` | 0 |
| `node tools/ui01/city-trial-gameplay.mjs` | 0 |
| `node tools/ui01/city-trial-intercept.mjs` | 0 |
| `node tools/ui01/city-classic-parity.mjs` | 0 |

**Board width (mixed cold):** 1672 **1037**; 1280 **750**; 768 **735**; 390 board **800**. **Review PNGs:** `/opt/cursor/artifacts/g1-*.png` (twelve files, unique SHA256).

## Remaining defects

- Phones/tablets keep full weather/metrics chrome; board tops remain within harness limits (390 ≤500 px, 768 ≤528 px).

## Recommendation

**GO** for UI-03G owner review on `codex/ui-01` (no `main` merge in this pass).