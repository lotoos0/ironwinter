# UI-03H · New city in the real game (completion pass)

**Branch:** `codex/ui-01` · **Owner base:** `c802a06dafbbb39b5741997d48dfeb54d23797a9`

## Summary

The isolated city renderer is the **default** city view in the normal web build. Players switch to the **classic** DOM city per account (`localStorage` plus in-memory session fallback). Chunk/render failures show classic with a notice; saved preference stays **modern** until the player chooses classic. Terrain diagnostics ship only in the `city-trial` build output.

**Artwork:** Owner declaration **2026-12-24** — commercial in-game use recorded in `assets/manifest.json`. The Vite **art guard** strips `?url` query suffixes on imports, covers jpg/jpeg/avif/svg in `load` and `generateBundle`, and scans JS/CSS chunks for `data:` image payloads.

## Migration stages

| Stage | Action | Gate |
| --- | --- | --- |
| 1 | `codex/ui-01` implementation (UI-03H) | STANDARD harnesses; owner visual review |
| 2 | Internal deploy with local art pack | Owner PL/EN 1672/1280/768/390 |
| 3 | Merge to `main` | Separate owner decision |
| 4 | Release candidate without art on disk | Guard passes; art-free playable (intercept harness) |
| 5 | Public **game deployment** | Separate owner authorization (in-game artwork already approved) |

## Rollback

- **Per player:** classic city view toggle (or automatic fallback notice).
- **Everyone:** redeploy previous web artifact; no database change.
- **Triggers:** duplicate/lost commands, inoperable city, crash on supported layouts, unapproved art in a public build, classic fallback broken.

## Tests

| Command | Responses | Proves (among other things) |
| --- | --- | --- |
| `node tools/ui01/city-h03.mjs` | **intercept** (`ui03h-checks`) | Bundle free of diagnostics; default modern view; chunk **retry without `reload`**; no-art **repair + cancel + build + upgrade** (one POST each); polling, storage blocks, keyboard widths |
| `node tools/ui01/city-trial-intercept.mjs` | intercept | Pending/uncertain command idempotency |
| `node tools/ui01/city-classic-parity.mjs` | intercept | Classic DOM parity vs baseline |
| `node tools/ui01/city-trial-diagnostics.mjs` | intercept | Diagnostics only in city-trial dist |
| `node --test tools/art-guard.test.mjs` | — | Art guard positives/negatives |
| `node tools/ui01/city-trial.mjs` | **real API** (iwui02 @8193) | Player behaviour, cold plate bytes |
| `node tools/ui01/city-trial-gameplay.mjs` | **real API** | Construction, cancel, upgrade, survival POST |
| `pnpm typecheck` / `pnpm test` | — | Types and unit tests |

### Cold transfer (normal build, Nordhafen twelve occupied, real API)

| Scale | twelveCold bytes | Harness id |
| --- | --- | --- |
| 1× | **834 586** | `chromium-1672-pl` |
| 2× | **1 685 524** | `firefox-1920-en` @2× DPR |

## Known limitations

- **Safari / WebKit:** not exercised in STANDARD harnesses.
- **Chunk retry harness:** uses Edge (Playwright `channel: 'msedge'`), not bundled Chromium — Chromium caches a failed dynamic `import()` and does not refetch the Trial chunk on retry without navigation.
- **No artwork:** On the map, occupied plots show level and temperature badges; the **building name** is not painted on the schematic lot (name appears in the plot panel and accessible labels).

## Screenshots (private store)

`ironwinter-ui-03h-2026-12-24/` — modern twelve-building, classic with top switch, fallback notice, no-art and no-art build panel (see prior pass descriptions).

## Commits (completion pass on `codex/ui-01`)

| SHA | Summary |
| --- | --- |
| `6b62402` | Art guard gaps + tests |
| `6303964` | City view retry, switch placement, session prefs |
| `7e15136` | Harness + `ui03h-checks` |
| `e156a8b`–`995fb44` | Harness green real API; docs |
| *(this pass)* | `ui03h-checks`: chunk retry without reload; deterministic no-art POSTs; `try/finally` art restore |

**Head:** latest commit on `origin/codex/ui-01` (includes rows above).

## Recommendation

Pending owner visual sign-off. Merge, deployment, and **UI-04** each need a separate owner decision.