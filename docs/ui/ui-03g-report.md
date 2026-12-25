# UI-03G · Playable city (city-trial) — closed

**UI-03G** and **UI-03G.1** are **closed**. The owner accepted them visually and functionally on **2026-12-24** (GO / ACCEPTED). Accepted product commit **`ae15e39`** · reviewed documentation head **`66c1a66cb1f4b93634d7e5de2b8b31bac4c1ba20`** · CI [run 51602265597](https://github.com/lotoos0/ironwinter/actions/runs/51602265597) green.

**Branch:** `codex/ui-01` · **Base reviewed:** `4a4b25d` · Pass 4b corrections and G.1 label work landed on `codex/ui-01` (fast-forward; no merge to `main`).

**Store:** `/cursor/stores/bot/ironwinter-ui-03g-2026-12-23/` (not in git).

Merging to `main`, production city migration and **UI-03H** each still need a separate owner decision.

## Checklist (owner pass 4 + 4b)

1. **Classic paused timer** — **accepted** (unchanged).
2. **Classic parity PL+EN** — **done** · `city-classic-parity.mjs` exit **0**; `sync-art-pack.mjs` copies city sprites/terrain **and** `apps/web/src/art/kit/runtime` into base `b64d3d1` before build; DOM + tolerant `.plot-grid` pixels all variants. Full-page mock pair: `classic-before-1672-pl.png` / `classic-after-1672-pl.png` (same frozen fixture). Both full-page captures measure **1672×3076** px; the only intentional visual diff is test-account email and missing menu/resource icons on the frozen before build (no extra trial-entry height). **Harness + screens.**
3. **Map / shell / badges / level 0** — **accepted** (unchanged).
4. **Small-screen information** — **done** · Removed `display:none` on `.world-line` and `.trial-compact-metrics`; compact wrap via smaller type/spacing. Harness at **390** and **768**: weather (°C), Ludność/Population, Magazyn/Storage visible; `role=alert` stale line on aborted `/city` refetch. Board portion ≥72px visible; limits **500** px (390) / **528** px (768). **Product + harness.**
5. **2 MiB art cap (live vs twelve)** — **done** · Live Nordhafen cold load measured **before** twelve-building reload; `2048×1024` B assert at **every** dpr. **Live 2×:** **786 050** B (`firefox-1920-en`, `firefox-390-pl`, `chromium-390-en`: terrain **517 810** + sprites **268 240**). Twelve-building intercepted reload separate (≤2 MiB). Earlier **2 273 394** B was live + twelve summed in one bucket. **Harness.**
6. **Paused workforce / screenshots** — **accepted**; `after-768-pl.png`, `after-390-en.png`, classic pair **retaken** with UI kit on base build. **Store.**

## Tests

Commands are grouped by the commit that last recorded exit **0** for that check (not every row re-ran on the final tree).

### On accepted product `ae15e39` (2026-12-24)

| Command | Exit |
| --- | ---: |
| `pnpm typecheck` | 0 |
| `pnpm --dir apps/web build:city-trial` | 0 |
| `node tools/ui01/city-trial.mjs` | 0 |
| `node tools/ui01/city-trial-intercept.mjs` | 0 |

### On `ab3ee37` (pass before G.1 polish rounds)

| Command | Exit |
| --- | ---: |
| `node tools/ui01/city-classic-parity.mjs` | 0 |
| `node tools/ui01/city-trial-gameplay.mjs` | 0 |

### On the round before the final G.1 product commit

| Command | Exit |
| --- | ---: |
| `pnpm --dir apps/web test` | 0 |
| `pnpm --dir apps/web build` (production) | 0 |

Pass 4b also recorded `city-trial.mjs` and `build:city-trial` at **0** during pass 4b; the final G.1 acceptance re-ran those two plus typecheck and intercept on **`ae15e39`**.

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

## UI-03G.1 · Final UX polish — closed (2026-12-24)

**Base:** `a2b1958` on `codex/ui-01` · Panel/icons/forms/layout/390 scroll accepted from `ab3ee37`; **≥1320 px** badge layout accepted from `ff6495d`; final pass **&lt;1320 status placement + harness union overlap** on **`ae15e39`**.

1. **≥1320 px** — Unchanged (`a2b1958` / `ff6495d`): badge/pin/progress, play grid `minmax(0,1fr) clamp(240px,20vw,320px)`, plot pin `top:88%`, damage wrap `top:24%` `max-width:48%` when needed.
2. **&lt;1320 px** — Level/temp stay `top:3%;right:4%` / `bottom:34%`. `trial-badge-status` centred on the lot at `top:1%` with `transform:translate(-50%,-100%)` so the painted box clears the level union by ≥1 px; no smaller fonts, ellipsis, or `left:40%` damage offset.
3. **Mixed fixture** — Two queue jobs (paused barracks plot 3 + L0 coal plot 5) + damaged command centre plot 1; overlap at **1672/1280/768/390** PL+EN. **1280** is map + panel **side-by-side** (not stacked).
4. **Harness** — Per-badge box/text checks; intra- and cross-plot overlap use the **union** of each badge’s `getBoundingClientRect()` and all `Range` text rects (no text-only shortcut). **`ff6495d` CSS fails** at **1280** and **768** on plot **1** (`trial-badge-level` vs `trial-badge-damage`, also `trial-badge-temp` vs damage) and plot **3** (`trial-badge-level` vs `trial-badge-pause`, also temp vs pause).
5. **Screens** — `/opt/cursor/artifacts/g1-mixed-{1672,1280,768,390}-pl.png` plus plot **0–5** crops under `crops/`; **390** map scrolled so plots **2** and **4** are visible.

See [Tests](#tests) above for which commands last ran on **`ae15e39`** vs earlier commits.

**Board width (mixed cold):** 1672 **1037**; 1280 **750**; 768 **735**; 390 board **800**. **Review PNGs:** `/opt/cursor/artifacts/g1-*.png` (twelve files, unique SHA256).

## Accepted limitations

Phones and tablets keep full weather/metrics chrome; board tops stay within harness limits (390 ≤500 px, 768 ≤528 px). Further accepted UI polish items are tracked in the [Final UI polish backlog](ui-polish-backlog.md).

## Recorded acceptance

**Accepted by the owner** on **2026-12-24** (visual and functional). Merging to `main`, production city migration and **UI-03H** each need a separate owner decision.