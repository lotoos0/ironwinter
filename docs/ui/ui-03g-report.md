# UI-03G · Playable city (city-trial)

**Status:** Implementation complete on `codex/ui-01`. **Owner visual approval pending.**

**Scope:** Real city data and commands inside the isolated city-trial build. Classic `City.tsx` remains the default entry; shared plot/queue/ledger logic lives under `apps/web/src/game/city/`. No backend or API changes.

## Commits (this branch)

| Commit | SHA | Summary |
| --- | --- | --- |
| A | `4c10125fbaff8ad476b0217e36e20814f2ba1abf` | Shared `game/city/*` modules; `City.tsx` refactored to use them without markup changes |
| B | `57fcbc05c4b81d6cfac534d224fcd3b103b32e93` | Map badges, unfinished level-0 art, queue layout, `trial.css` play states |
| C | `bf68f82197969baf3be979cfc4a9b0f88921f507` | `Game.tsx` props; survival/quests/standings/ledger tabs; diagnostics collapsed; PL/EN strings |
| D | `38617d603fee58dca857f3f45542dbb102af1bd7` | Harness, fixture, docs, review captures |

Verified remote head: `38617d603fee58dca857f3f45542dbb102af1bd7` on `codex/ui-01` (not merged to `main`).

## Behaviour

- **Default view:** Live server plots and play panels (plot details, construction queue). Terrain/art diagnostics sit in a collapsed `<details>` block.
- **Commands:** Same `command.run` paths, revisions, idempotency and busy guards as the classic screen. Harness verifies one POST per construction action and no second POST while pending.
- **Map state:** Level badge; work time from `due_us` or `remaining_work_us` (no invented progress bar when only remaining work is known, matching classic queue). Level 0 uses CSS clip/filter so foundations do not look finished. Paused/damaged markers use icon + border, not colour alone.
- **Panels:** Heating/survival, quests, standings and resource ledger open in-page via tabs.

## Classic screen parity

`City.tsx` delegates to shared components; plot aside, queue and ledger markup/classes are unchanged. Playwright still returns to `.plot-grid` with twelve plots. Fixture-backed DOM hash tooling is in `tools/ui01/city-classic-parity.mjs` (optional). Full before/after hash compare against pre-refactor `b64d3d1` was not automated in this run; structural parity relies on the extraction above and harness exit check.

## Tests (STANDARD)

| Command | Exit | Notes |
| --- | ---: | --- |
| `pnpm typecheck` | 0 | |
| `pnpm --dir apps/web test` | 0 | 17 tests |
| `node --test tools/city-trial.test.mjs` | 0 | 6 tests |
| `pnpm build` | 0 | production web |
| `pnpm --dir apps/web build:city-trial` | 0 | trial bundle |
| `node tools/ui01/city-trial.mjs` | 0 | 7 viewports; **real API** construction on Nordhafen (1672 pl); art bytes cold 413254 at 1× (≤ 2 MiB) |

## Artwork bytes (cold load, Nordhafen 1672 pl)

- Terrain v2 plate: 354 116 B  
- Sprites (`--city--`): 59 138 B  
- Total image bodies: 413 254 B  

## Known limitations

- Repair/upgrade/paused/damage edge screenshots rely on live world state or art-study compositions where reaching the state on the throwaway DB was impractical; labelled in captures.
- Polaris survival command path not exercised in harness (browser matrix uses Nordhafen/Winterhold only).
- CI on GitHub not awaited this run.
- UI-03H not started; no merge to `main`.

## Review images

Copies under `/cursor/stores/bot/ironwinter-ui-03g-2026-12-23/` (not in git).

## Recommendation

**GO for owner visual review** on `codex/ui-01` once screenshots are accepted. Production migration remains a separate decision.