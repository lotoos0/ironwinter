# UI-03D · Building delivery and visual QA

**GO for the isolated renderer, pending owner acceptance.** Distribution remains on hold. The normal city screen, server restrictions, catalogs, independent heat geometry, terrain v2, navigation and gameplay are unchanged.

## Reproduction

Run at repository root with Python 3.12 and Pillow 12.2.0. Use the same Pillow wheel and codec versions for byte comparisons. The private owner PNGs and previously exported terrain and Game Shell files must be present for complete browser review.

```sh
python -m pip install Pillow==12.2.0
python tools/ui01/city_art.py
python tools/ui01/city_art.py railway_station
python -m unittest discover -s tools/ui01 -p test_city_art.py
pnpm test
pnpm typecheck
pnpm build
pnpm --dir apps/web build:showcase
node tools/ui01/verify.mjs
pnpm --dir apps/web build:city-trial
node tools/ui01/city-trial.mjs
node tools/ui01/shell.mjs
```

The previous Node entry point delegates to Python and accepts PYTHON as an executable override. The last two scenarios require the isolated iwui02 API on port 8193 and exclusive preview port 4188, with the local operator credential supplied to the shell harness. Single-ID export updates the selected family and shared metadata. Run a complete export to refresh the contact sheet. Without private inputs the two image artifact tests skip, while the metadata tests still run.

## Source and registration audit

[Inventory](asset-inventory.md) and [mapping](../../tools/ui01/buildings.json) cover 24 distinct sources and all supported catalog IDs. All are RGBA PNGs. R14 and R17 are 1536 × 1024, the other 22 are 1254 × 1254. No duplicate hashes or missing IDs. The new paths build/steelworks.png and build/command_center.png match earlier source hashes. Original paths for seven descriptive filenames are retained. The [manifest](../../apps/web/src/city-trial/sprites.json) records raw alpha bounds as exclusive right and bottom coordinates, visible trim as left/top/width/height, status, file dimensions, byte counts and hashes. [Provenance](../../assets/manifest.json) records the source and delivery hashes. Unrelated records are unchanged.

- The processor removes isolated dust at alpha ≤8 without alpha ≥32 within two pixels. It borrows neighboring RGB only on low-opacity white-on-dark or green fringes, retaining opacity. Visible trim uses alpha >8. Invalid modes, unusable alpha, suspect opaque backgrounds, duplicate sources and unsafe new front edges stop processing before publication. This heuristic cannot certify every ambiguous edge.
- Each private review PNG uses a centered 1260 px long side on 1536 × 1536 RGBA, giving at least 138 px transparent margin. The tight Q90 WebPs use the same cleaned crop directly, with lossless alpha and a 1/64-width gutter. This avoids resampling an enlarged review PNG and avoids making transparent margins clickable. The inspector reuses the same density choices.
- Logical width and base center determine placement independently of the review canvas. R9–R20 retain pivots and widths. The alpha trim changes the Workshop and Command Center top offsets by less than 0.2 logical pixels. R21–R32 specify the distance from the trimmed lower edge to the anchor in board units. Solid pixels must fit the front slopes of the standard diamond. Selection stays on the server lot, depth follows anchor Y. No per-sprite gameplay heat radii were introduced. The three existing heat ellipses remain in anchors.json.
- The city has 12 plots including 2 fixed buildings. Two additional read-only study layouts rotate through the 12 newcomers on the 10 variable plots. The original full and vacancy/lock studies remain available. Live mode maps real server IDs directly.

## Storage and transfer

All values are bytes. Normalized masters stay local. Totals describe active files in the manifest, excluding old local derivatives left from earlier reviews.

| Collection | Source PNG | Normalized PNG | Small WebP | Large WebP | Total active WebP |
| --- | ---: | ---: | ---: | ---: | ---: |
| R9–R20 | 24979065 | 23828821 | 357474 | 1146080 | 1503554 |
| R21–R32 | 19569217 | 22555915 | 311914 | 999780 | 1311694 |
| All | 44548282 | 46384736 | 669388 | 2145860 | 2815248 |

The previous 12 families used 4,929,852 bytes across three sizes. Two sizes for all 24 save 2,114,604 bytes (42.9%). The generator receives 320/640 px, other buildings 256/512 px. Retired sizes remain private and excluded from imports.

| Comparable initial 12-plot study | UI-03C | Terrain | UI-03D sprites | UI-03D cold | Saved | Warm |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1× | 782736 | 354116 | 357474 | 711590 | 71146 | 0 |
| 2× | 1839446 | 517810 | 1064392 | 1582202 | 257244 | 0 |

Preview-server WebP/SVG response bodies from trial entry through initial decode exclude the shell, headers and subsequent inspector or study changes. The tower can use the small file at 2×. Both initial measurements pass the unchanged 2 MiB limit. Different city compositions vary.

## Evidence and limits

Local output/ui-03d/contact.png compares all 24 at board scale on steel, pale snow and the approved plate with a ground diamond and center marker. Output under output/playwright/ui-03d/ includes buildings, batch1, batch2, registration-rings, live and per-building sweeps. The mobile board intentionally pans within its viewport. No apparent missing antenna, wire, smoke plume, intrusive fringe or floating foundation at reviewed scale. The Generator remains flagged review-source-edge because the original smoke meets the top border. No reconstruction was attempted. The art has owner design approval, with distribution rights and UI-03D acceptance separate.

Five Python checks including private artifact tests, 20 tooling tests, 17 web tests, Ruff, type checking, production, showcase and trial builds passed. Repeated full and individual exports reproduced manifest and geometry hashes. Eight showcase and eight shell checks passed. Seven city scenarios covered Edge and Firefox, PL/EN, desktop, tablet, mobile, two isolated worlds, live inspection and return. Every new building was also clicked at each variable position on desktop. The matrix does not exhaust every adjacency. Existing proxy disconnect and bundle-size warnings remain. No production rollout or further UI work is included.
