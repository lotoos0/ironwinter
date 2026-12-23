# UI-03G · Playable city (city-trial) — pass 4

**Branch:** `codex/ui-01` · **Base reviewed:** `75dab31` · **Verified:** pass-4 product + harness on `codex/ui-01` (fast-forward above `75dab31`; no merge to `main`).

**Store:** `/cursor/stores/bot/ironwinter-ui-03g-2026-12-23/` (not in git). Withdrawn pass-3 claims: Hud/nav hidden in trial, 2560 KiB art cap, classic after from live API / different cities, level-0 bright clip art, badge self-overlap skip, stale breakpoint PNGs.

## Checklist (owner pass 4)

1. **Game shell in trial** — **done** · Hud, `#rail-trigger`, `#destinations`, Escape on rail restored (`Game.tsx` matches `6991fda` behaviour). Trial layout compacts chrome (`trial-above-board`, diagnostics below board); Production / Quests nav open trial survival / quests panels (`trialPanel`, `#survival-heading` / `#quest-heading`). Harness asserts `.hud` + reachable nav. **Board top (px, shell on):** 1672→333/289, 1280→333, 768→504, 390→415–417 (`city-trial.mjs` `boardTops`). **Product + harness.**
2. **Classic parity PL+EN** — **done** · `city-classic-parity.mjs` exit **0**: frozen `classic-city-nordhafen` clock, art pack synced into base `b64d3d1` build and current build; DOM digest match all 8×2 variants; `.plot-grid` pixel compare (≤0.3% tolerant channel diff). Evidence PNGs: `output/playwright/ui-03g/parity/classic-*-{pl,en}-*.png`; store copies `classic-before-1672-pl.png` / `classic-after-1672-pl.png` (same fixture mock on base vs current, pack both sides). **Harness.**
3. **Badge overlap** — **done** · Level vs temp separated (level top-right, temp mid-right); intra-plot pin/badge/progress check; inter-plot badge vs pin/badge/label only. Twelve-occupied + live paths in `city-trial.mjs` exit **0**. **Product + harness.**
4. **Level 0 unfinished art** — **done** · No roof `clip-path`; whole sprite `grayscale` + lowered brightness/opacity; foundation scaffold `::after`; selected integrated state keeps desaturated (no full-colour brighten). `intercepted-level0-construction.png`, `live-level0-construction.png`. **Product + screens.**
5. **2 MiB art cap** — **done** · `2048×1024` B restored everywhere (removed 2560 KiB). Twelve-building cold plate capped in `city-trial.mjs` + `city-trial-art-twelve.mjs` (2× plate **1 692 160** B ≤ 2 MiB; sprites+terrain **1 487 344** B per art-twelve table). Live partial-city 2× loads not capped (≠ twelve-building proof). **Harness.**
6. **Paused workforce fixture** — **done** · Plot 4 `coal_mine` level **1** + paused upgrade job (parity, intercept, screens); no “Pusta działka” + “Wstrzymano” together. `intercepted-paused-workforce.png`. **Fixtures + screens.**
7. **Screenshot store** — **done** · Removed superseded `1280-en*`, `390-board*`, `768-board*`, `classic-after-1672.png`; retook views after shell/layout/CSS changes (`city-trial-screens.mjs` exit **0**). **Store.**
8. **Real API / intercept / gameplay** — **done** · `city-trial-intercept.mjs` **0**, `city-trial-gameplay.mjs` **0** (API `127.0.0.1:8193`). **Real API + intercepted.**

## Tests (pass 4)

| Command | Exit |
| --- | ---: |
| `pnpm typecheck` | 0 |
| `pnpm --dir apps/web test` | 0 |
| `pnpm --dir apps/web build` | 0 |
| `pnpm --dir apps/web build:city-trial` | 0 |
| `node tools/ui01/city-classic-parity.mjs` | 0 |
| `node tools/ui01/city-trial.mjs` | 0 |
| `node tools/ui01/city-trial-gameplay.mjs` | 0 |
| `node tools/ui01/city-trial-intercept.mjs` | 0 |
| `node tools/ui01/city-trial-art-twelve.mjs` | 0 |
| `node tools/ui01/city-trial-screens.mjs` | 0 |

### Board top with shell (`.trial-board`, scroll 0, `city-trial.mjs`)

| Width | Board top (px) |
| --- | ---: |
| 1672 | 289–333 |
| 1920 @2× | 289 |
| 1280 | 333 |
| 768 | 504 |
| 390 @2× | 415–417 |

### Artwork (12 occupied, intercepted cold)

| DPR | Sprite bytes | Terrain bytes | Plate bytes |
| --- | ---: | ---: | ---: |
| 1× | 328 642 | 354 116 | 682 758 |
| 2× | 969 534 | 517 810 | 1 487 344 (art-twelve); harness twelve reload ≤ 2 MiB |

## Remaining defects

- Classic grid pixels differ slightly between base `b64d3d1` and current bundles at sub‑0.3% area (anti-alias); DOM identical — parity gate uses tolerant compare on `.plot-grid` shots.
- Mobile board top ~415–504px with full Hud + collapsed rail: board starts in first screen; plot panel / survival body still below fold until scroll (by design).

## Recommendation

**GO** for UI-03G owner review on `codex/ui-01` after pass 4 (store PNGs; no `main` merge in this pass).