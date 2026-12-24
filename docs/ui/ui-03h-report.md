# UI-03H · New city in the real game

**Branch:** `codex/ui-01` · **Owner:** implementation GO **2026-12-24** · **Visual acceptance:** pending.

## Summary

The isolated city renderer is the **default** city view in the normal web build. Players can switch to the **classic** DOM city per account (`localStorage`). A render error shows classic with a notice without changing the saved preference. Terrain diagnostics remain only in the `city-trial` build output.

**Artwork:** Owner declaration **2026-12-24** records commercial in-game use of AI-generated assets (OpenAI ChatGPT; EU Terms basis) in `assets/manifest.json`. The Vite **art guard** rejects unapproved, changed or unregistered images in production bundles (including CSS data URIs). Generators still emit `internal-review` until a new hash is approved.

## Migration stages

| Stage | Action | Gate |
| --- | --- | --- |
| 1 | `codex/ui-01` implementation (this pass) | STANDARD tests; owner visual review pending |
| 2 | Internal deploy with local art pack | Owner PL/EN 1672/1280/768/390 |
| 3 | Merge to `main` | Separate owner decision |
| 4 | Release candidate without art on disk | Guard passes; art-free playable |
| 5 | Public release with art | Separate distribution authorization |

## Rollback

- **Per player:** classic city view toggle (or automatic fallback notice).
- **Everyone:** redeploy previous web artifact; no database change.
- **Triggers:** duplicate/lost commands, inoperable city, crash on supported layouts, unapproved art in a public build, classic fallback broken.

## Tests (this pass)

| Command | Role |
| --- | --- |
| `pnpm typecheck` / `pnpm --dir apps/web test` | Unit + types |
| `node --test tools/art-guard.test.mjs` | Guard positives/negatives |
| `node tools/city-trial-diagnostics.mjs` | Diagnostics only in `ui-03a-dist` |
| `node tools/ui01/city-h03.mjs` | Default view, preference, bundle check (**intercepted**) |
| `node tools/ui01/city-trial-intercept.mjs` | Command edge cases (**intercepted**) |
| `node tools/ui01/city-trial.mjs` | Player behaviour (**real API** when iwui02 up) |
| `node tools/ui01/city-classic-parity.mjs` | Classic DOM parity after explicit classic switch |

Review screenshots (private store only): `ironwinter-ui-03h-2026-12-24/`.

## Recommendation

**GO** for owner visual review on `codex/ui-01`. Merge to `main`, deployment and **UI-04** each need a separate owner decision.