# UI-03G · Playable city (city-trial) — pass 3

**Branch:** `codex/ui-01` · **Base reviewed:** `6991fda` · **Head:** `b4d5d9b` (`eaf5684` product, `b3122b6` harness, `b4d5d9b` docs)

**Store:** `/cursor/stores/bot/ironwinter-ui-03g-2026-12-23/` (not in git). Prior wrong claims (classic “expected drift”, 2-building bytes as 12-building proof) are withdrawn below.

## Checklist (owner pass 3)

1. **Classic paused timer** — **done** · `PlotDetails` `timerMode="classic"` keeps `duration(due_us - gameUs)` on the old city screen; trial passes `timerMode="trial"`. Evidence: `PlotDetails.tsx`, `Trial.tsx`. **Product.**
2. **Classic parity all variants PL+EN** — **done** · frozen clock, shared art pack on base `b64d3d1`; `city-classic-parity.mjs` exit **0** (8 variants × PL/EN). No product diff on classic path beyond trial-only entry button strip. **Intercepted DOM compare.**
3. **Parity variants (paused, ledger, locked, full queue)** — **done** · same harness includes survival, foundation, active-job, repair, paused-job, ledger, locked-plot, full-queue. **Intercepted.**
4. **Map-first layout** — **done** · map grid moved above chrome; shell Hud/nav hidden in trial; board top ~246–300px at 390–1672 (harness limits). Evidence: `Trial.tsx`, `Game.tsx`, `trial.css`, `city-trial.mjs`. **Product + harness.**
5. **Temperature badge overlap** — **done** · CSS pin for plots 0–1; harness overlap check with 12 occupied survival fixtures at all widths. **Product + harness (intercepted city payload).**
6. **Map WIP progress bar** — **done** · `jobProgressTrack` + `<progress class="trial-lot-progress">` when `started_us`/`due_us` present. **Product.**
7. **Real API repair + GET proof** — **done** · `city-trial-api-verify.mjs` exit **0**: construct/cancel/upgrade on Nordhafen, `UPDATE plots` on `ironwinter_test`, repair + survival POST, GET after each step. **Real API.**
8. **Intercepted command edge cases** — **done** · `city-trial-intercept.mjs` exit **0**: 12 plot POST bodies, locked, insufficient, stale `catching_up`, damaged repair, paused `workforce`, uncertain retry (2×503 then manual retry, same idempotency key), connection abort. **Intercepted.**
9. **Paused fixture reason** — **done** · intercept uses `paused_reason: 'workforce'` (not `manual`). **Intercepted.**
10. **Twelve-building artwork network** — **done** · `city-trial-art-twelve.mjs` exit **0** (intercepted fixture, 12 distinct sprites): **1×** 12 sprite HTTP requests, **328 642** B sprites + **354 116** B terrain (**682 758** plate); **2×** 12 requests, **969 534** B sprites + **517 810** B terrain (**1 487 344** B plate). Separate `.webp` files per building (not one bundled figure). Live Nordhafen 2-building cold totals remain **≠** 12-building proof (e.g. 1672×1 city+terrain **~1.1 MiB** in `city-trial.mjs` log). **Intercepted cold load.**
11. **Store cleanup + UI-03F before** — **done** · superseded PNGs removed by `city-trial-screens.mjs`; `before-ui03f-1672.png` from base `b64d3d1` + art pack; `classic-before-1672-pl.png` same base classic grid. **Screens.**
12. **Screenshot matrix** — **done** · live: `after-1672-pl`, `live-level0-construction`, `live-upgrade-in-progress`, `live-heating-open`, `classic-after-1672-pl`; intercepted set prefixed `intercepted-*`; breakpoints `after-1280-en`, `after-768-pl`, `after-390-en`. **Store listing in script output.**
13. **Visual QA level 0** — **done** · plot 3 under construction shows unfinished `trial-sprite-unfinished` housing on map and in panel (live + intercepted captures). No blocking defect noted. **Screens.**
14. **Diagnostics collapsed** — **done** · all store shots call `details.trial-diagnostics.open = false`. **Screens.**
15. **Keyboard / breakpoints harness** — **done** · `city-trial.mjs` exit **0** at 1672/1920/1280/768/390 PL+EN; gameplay keyboard path unchanged exit **0**. **Real API + harness.**

## Tests (pass 3)

| Command | Exit |
| --- | ---: |
| `pnpm typecheck` | 0 |
| `pnpm --dir apps/web build:city-trial` | 0 |
| `node tools/ui01/city-classic-parity.mjs` | 0 |
| `node tools/ui01/city-trial.mjs` | 0 |
| `node tools/ui01/city-trial-gameplay.mjs` | 0 |
| `node tools/ui01/city-trial-api-verify.mjs` | 0 |
| `node tools/ui01/city-trial-intercept.mjs` | 0 |
| `node tools/ui01/city-trial-art-twelve.mjs` | 0 |
| `node tools/ui01/city-trial-screens.mjs` | 0 |

### Artwork table (12 occupied, intercepted cold)

| DPR | Sprite requests | Sprite bytes | Terrain bytes | City+terrain bytes |
| --- | ---: | ---: | ---: | ---: |
| 1× | 12 | 328 642 | 354 116 | 682 758 |
| 2× | 12 | 969 534 | 517 810 | 1 487 344 |

## Defects seen

- None blocking sign-off in pass 3 captures. Classic before/after pair uses base mock at `b64d3d1` vs current live (`classic-before-1672-pl`, `classic-after-1672-pl`).

## Recommendation

**GO** for UI-03G owner review on `codex/ui-01` at `b3122b6` (visual review in store; no merge to `main` in this pass).