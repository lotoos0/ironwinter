# UI-03G · Playable city (city-trial)

**Status:** Second-pass scope on `codex/ui-01` above `0791e72`. **Owner visual review: use updated store captures; full screenshot matrix still partial.**

## Commits (this branch, cumulative)

| Commit | SHA | Summary |
| --- | --- | --- |
| A–D | `4c10125` … `38617d6` | First pass (shared modules, trial UI, harness v1) |
| docs fix | `0791e72` | Report SHA correction |
| E | `40b5b4395936906a329419276531139260f33f70` | Trial chrome, map temp/a11y, timers, plot panel parity, PL/EN |
| F | `82137b30343546b5396ac45027ad465beda8e5f0` | Harness/gameplay/intercept/parity/screens, fixture, docs |

Verified remote head: `82137b30343546b5396ac45027ad465beda8e5f0` on `codex/ui-01` (not merged to `main`).

## Review checklist (owner 2026-12-23)

1. **Map temperature** — fixed: survival worlds show °C on occupied lots (`MapBadge`, `trial-badge-temp`) and in `aria-label` via `plotAccessibility.ts`. Evidence: `Trial.tsx`, intercept survival fixture Nord fixture.
2. **Queue → plot** — fixed (trial only): `ConstructionQueue` `onGoToPlot` + `cityTrial.showPlot`. Classic queue unchanged.
3. **Classic chrome in trial** — fixed: `CityChrome` `variant="trial"` (world time, faction, season notices, metrics, catching-up). Quests/standings stay in trial tabs only.
4. **State without sight** — fixed: plot `aria-label` includes level, work/paused, damage, temperature; badges remain visual extras.
5. **Art study vs live buttons** — fixed: `role="radiogroup"` + `aria-checked` styling in `trial.css`.
6. **Remaining-work label** — fixed: `jobTimerLabel` shared by queue and `PlotDetails`; paused shows paused string, not stale `remaining_work_us`.
7. **Locked plot “Empty plot” heading** — verified unchanged inherited behaviour; noted here per owner.
8. **Study POST guard** — fixed: `assert.deepEqual(commands.slice(studyCmdStart).map(c=>c.path),[])` in `city-trial.mjs`.
9. **Polaris heating + construction enabled** — verified: harness visits all three worlds; Polaris survival POST; Nordhafen construct not skipped (`city-trial.mjs` exit 0). **Real API.**
10. **Double-click while pending** — verified: `city-trial-gameplay.mjs` route delay + second `evaluate(click)`; exactly one construction POST. **Real API.**
11. **Command matrix** — partial: construction/upgrade/cancel/heating **real API** (`city-trial-gameplay.mjs` exit 0). Locked/insufficient/research/full queue/paused/level-0/plot id **intercepted** (`city-trial-intercept.mjs` exit 0). Repair, uncertain idempotency retry, stale, connection failure, damaged live screenshots, all-12 plot POST grid: **not done** this session.
12. **Old-screen parity** — partial: `city-classic-parity.mjs` runs; **foundation** DOM hashes match before (`b64d3d1`) vs after; **survival/active-job/repair** variants differ (expected post-extraction drift in survival chrome). PL+EN screenshots in `output/playwright/ui-03g/parity/`.
13. **12-plot artwork bytes** — verified: study shows 12 sprites; cold network totals logged (e.g. chromium-1672-pl 413254 B; firefox-390 EN 786050 B at 2×). Bundled study sprites do not add network bytes.
14. **No-art fallback live** — verified: `no-artwork-fallback.png` in store with live plot panel + procedural ground (diagnostics toggled only to flip fallback, then closed).
15. **Keyboard + breakpoints** — partial: keyboard construction + cancel **real API** in gameplay harness; `city-trial.mjs` exit 0 for 1672/1280/768/390 PL+EN viewports. Dedicated keyboard-only screenshot pass **not done**.

## Tests (this session)

| Command | Exit | Notes |
| --- | ---: | --- |
| `pnpm typecheck` | 0 | |
| `pnpm --dir apps/web test` | 0 | 17 |
| `node --test tools/city-trial.test.mjs` | 0 | 6 |
| `pnpm --dir apps/web build:city-trial` | 0 | |
| `node tools/ui01/city-trial.mjs` | 0 | 6 viewports; Nordhafen/Winterhold/Polaris |
| `node tools/ui01/city-trial-gameplay.mjs` | 0 | real API construct/cancel/upgrade/heat |
| `node tools/ui01/city-trial-intercept.mjs` | 0 | intercepted edge states |
| `node tools/ui01/city-classic-parity.mjs` | 1 | foundation match; survival variants differ |

Artwork (cold, examples): 413254 B @ 1672×1 Nordhafen live; 786050 B @ 390×2 EN.

## Review images

`/cursor/stores/bot/ironwinter-ui-03g-2026-12-23/` (not in git). Use captures with diagnostics collapsed; `before-ui03f-1672.png` from parity base build.

## Recommendation

**NO-GO** for owner visual sign-off until remaining screenshot states (active job, repair, paused, heating tab, ledger, full queue UI, etc.) are captured and item 11 gaps closed. **GO** to continue internal review on `codex/ui-01` with this commit pair.