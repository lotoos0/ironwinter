# UI-03C · Building expansion on approved terrain v2

**Technical recommendation — GO for each of R18, R19 and R20 at the tested sizes.** Owner visual sign-off and distribution clearance remain open. No production migration.

## Asset preparation

All three owner originals are 1254 × 1254 RGBA PNGs. Rectangles below use source pixels in left, top, width, height order. The first rectangle is the visible trim at threshold 8 after cleanup. The second is the measured base used to calculate the ground center and uniform scale. Heights include smoke and antennas.

| ID | Visible bounds | Base | Dust removed / fringe RGB corrected | WebP bytes at small / medium / large |
| --- | --- | --- | --- | --- |
| R18 warehouse | 81 252 1098 800 | 81 717 1098 335 | 9267 / 406 | 24648 / 79586 / 236708 |
| R19 power_plant | 113 104 1011 1052 | 113 734 1011 422 | 13955 / 437 | 28380 / 91496 / 260750 |
| R20 guard_tower | 239 81 766 1106 | 239 890 766 297 | 11977 / 595 | 38452 / 119138 / 218074 |

Run `node tools/ui01/city-art.mjs` with private sources available. The exporter clears pixels at alpha ≤8 without a neighbor at alpha ≥32 within two pixels. For white-on-dark or green fringe pixels below alpha 96 it copies nearby stronger foreground RGB, retaining opacity. Inspection on dark steel and pale snow showed intact railings, smoke and snow edges with no conspicuous colored halo. Q90 exports retain partial alpha and verified clear gutters. Widths are 256/512/1024 except R20 at 256/512/768 to avoid enlargement. Repeat export reproduced metadata and hashes. All previous registry entries matched. See [measurements](city-sprite-standard.md) and [hashes](../../assets/manifest.json).

## Placement and selection

[Expansion](../../apps/web/src/city-trial/expansion.json) fills only the three sample gaps. The original study retains vacancy and locks. Repeated copies exercise geometry only. Server rules, live plots, terrain, anchors, heat ellipses and Y depth order remain unchanged. Internal IDs are zero-based. Display numbers start at one.

| Asset | Result | Observation |
| --- | --- | --- |
| Warehouse | GO · ID 9 | Width 182 put the snowy front edge 0.96 units beyond the diamond. Width 178 now contains it, with visible clearance at both lateral boundaries. |
| Power Plant | GO · ID 10 | Width 166 keeps both plumes visible. Even at ID 11 the padded image begins about 7 units below the top edge. Keep this margin. |
| Guard Tower | GO · ID 11 | Width 110 keeps the mast clear and neighboring pins accessible. The limited source width constrains future zoom. |

For each sprite the exporter rejects any solid pixel (alpha >128) beyond the front slopes of the 186 × 96 lot. The browser checks all ten variable positions per asset for clipping and direct image clicks. IDs 2–3 flank the generator, 4–5 test rear clearance, 6–7 test foreground overlap, 8 tests the bottom edge, 9–10 the sides and 11 the top. No floating bases or obscured selection targets observed. Ordinary image rectangles can overlap. The generator still draws in front of headquarters. These checks cover the full mixed study and three repeated layouts, not every possible neighbor permutation.

## Network and verification

Actual preview server image body bytes from trial entry through initial decode, excluding the already loaded shell, headers and later selections. Warm visits reopen after reload.

| Density | Terrain | Sprites | Cold total | Warm | Remaining under 2 MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1× | 354116 | 428620 | 782736 | 0 | 1314416 |
| 2× | 517810 | 1321636 | 1839446 | 0 | 257706 |

Keep the budget unchanged. Recheck when adding production overlays. The public build scan found no city trial code or artwork.

- `pnpm test` passed 19 tooling and 17 frontend tests. `pnpm typecheck`, `pnpm build`, and `pnpm --dir apps/web build:showcase` and `build:city-trial` passed.
- `node tools/ui01/verify.mjs` passed eight showcase cases. City and shell use the isolated iwui02 API on port 8193, sequentially on preview port 4188.
- Local evidence under `output/playwright/ui-03c/` uses browser-width-language-world prefixes. See buildings, warehouse, power_plant, guard_tower, registration-rings, rings, sweep, empty, locked and live captures. Keep sources, derivatives and captures private.
- `node tools/ui01/city-trial.mjs` passed six cases. Edge at 1672 PL exercised Nordhafen and Winterhold. Edge 1280 EN and 390 EN and Firefox 1920 EN and 390 PL exercised Nordhafen. Each case checked 30 placements, numbered controls, registration, rings, locks, live server state, zero mutation requests during inspection and return to the functional city.
- `node tools/ui01/shell.mjs` passed eight cases. Vite logged intermittent WebSocket reset/abort warnings during the browser runs. No page errors or failed assertions. The production build still reports a large chunk warning.
