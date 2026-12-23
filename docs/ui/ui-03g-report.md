# UI-03G · Playable city (city-trial) — pass 4 (+ owner pass 4b)

**Branch:** `codex/ui-01` · **Base reviewed:** `4a4b25d` · **Verified:** pass-4b corrections on `codex/ui-01` (fast-forward; no merge to `main`).

**Store:** `/cursor/stores/bot/ironwinter-ui-03g-2026-12-23/` (not in git).

## Checklist (owner pass 4 + 4b)

1. **Classic paused timer** — **accepted** (unchanged).
2. **Classic parity PL+EN** — **done** · `city-classic-parity.mjs` exit **0**; `sync-art-pack.mjs` copies city sprites/terrain **and** `apps/web/src/art/kit/runtime` into base `b64d3d1` before build; DOM + tolerant `.plot-grid` pixels all variants. Full-page mock pair: `classic-before-1672-pl.png` / `classic-after-1672-pl.png` (same frozen fixture). Heights **3076** vs **3115** px — current bundle adds trial entry control + margin in workspace only (classic grid digest still matches). **Harness + screens.**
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

## Remaining defects

- Classic full-page shots differ by **39** px height (trial entry button strip on current build only); grid parity unchanged.
- Tablets/phones show more chrome above the board than pass-4b hides; board still enters first screen per harness.

## Recommendation

**GO** for UI-03G owner review on `codex/ui-01` (no `main` merge in this pass).