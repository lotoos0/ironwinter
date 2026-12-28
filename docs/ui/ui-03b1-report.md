# UI-03B.1 · Terrain integration and validation

**Decision recommended — request a corrected plate before production.** The snow, lighting and perimeter vegetation suit the existing buildings. The terrain is usable for trial review. All twelve painted pads miss their ground anchors. Do not shift the buildings, resize their bases or paint permanent roads to match this revision.

## Source and registration

The owner supplied design/references/city_terrain_base.png, 3,608,200 bytes, 1546 × 1017, opaque 8-bit sRGB. SHA-256 before and after export was 422e61954a160ed9450665070a5e4d50501ea04c2c0f97880b3f5c36f7ee61d1. The source and outputs stay local. The [registry](../../assets/manifest.json) records both derivatives and the pending distribution rights.

The [exporter](../../tools/ui01/terrain.mjs) uses centered aspect-preserving cover at the [approved logical dimensions](../../apps/web/src/city-trial/anchors.json). The aspect mismatch is about 0.08%. Fitting by height discards roughly 0.46 logical pixels on each horizontal edge. This does not account for offsets of several dozen pixels. The high-density candidate retains native resolution. It supplies about 1.29 source pixels per logical pixel at reference size. It cannot provide native 2400 × 1580 detail. No enlargement, regional warping or position correction was applied.

The [trial](../../apps/web/src/city-trial/Trial.tsx) retains the UI-03A launcher in the separate city-trial build. Select Terrain only, Registration, Buildings or Inspect plots. Heat ellipses, road guides, footprint and selection strokes, plot buttons and sprites are independent of the plate. Terrain only suppresses all overlays. The procedural ground is selectable and returns automatically if the WebP is unavailable. The roads are test guides only. The study is a placement sample. Live plots uses actual server state. Neither path issues city commands.

## Clearance assessment

The [alignment CSV](ui-03b1-alignment.csv) uses zero-based server IDs, also shown in Registration. The interactive pins display one-based player numbers. The exporter searches for the brightest inward snow transition on four sides of a candidate diamond in a blurred grayscale copy of the source. It samples 19 points per side, comparing points five pixels inside and outside vertically. Search uses two-pixel center steps within ±30 horizontally and −56 to +12 vertically, with variable half-widths and heights. Coverage is the share of the approved diamond's pixel centers inside the estimated clearing. Irregular painted edges and shadows make these estimates approximate. They measure foundation fit, not the opaque area of sprite roofs. Registration screenshots independently confirm the direction of the errors. Estimates never enter the renderer.

| ID | Study | Estimated clearing center | Approved center | Approx. covered | Move painted clearing right/down |
| ---: | --- | --- | --- | ---: | --- |
| 0 | Generator | 594,383 | 600,415 | 59% | +6,+32 |
| 1 | Command center | 505,258 | 515,284 | 52% | +10,+26 |
| 2 | Steelworks | 355,403 | 365,441 | 39% | +10,+38 |
| 3 | Refinery | 833,407 | 835,441 | 45% | +2,+34 |
| 4 | Coal mine | 276,258 | 296,282 | 55% | +20,+24 |
| 5 | Oil derrick | 906,258 | 904,282 | 55% | −2,+24 |
| 6 | Workshop | 299,543 | 327,581 | 39% | +28,+38 |
| 7 | Greenhouse | 885,549 | 873,581 | 45% | −12,+32 |
| 8 | Iron mine | 590,648 | 600,688 | 46% | +10,+40 |
| 9 | Empty | 90,396 | 104,430 | 45% | +14,+34 |
| 10 | Locked | 1098,400 | 1096,430 | 53% | −2,+30 |
| 11 | Locked | 730,124 | 740,148 | 66% | +10,+24 |

- **Contact and scale.** All nine occupied bases extend onto rough snow below the painted pads. Pale strips are exposed behind buildings. The largest discrepancies are at the steelworks and workshop. The command center and generator retain correct depth order. No evidence requires changing sprite scale or pivots.
- **Obstructions.** No obvious tree trunks or large boulders inside the twelve masks. Uneven rocky snow rims cross the lower portions, especially 2, 6, 7 and 8. Inspect the left tip of 9 for loose rock and the nearby outcrop. The lower-right outcrop beside 7 is outside the diamond. Keep these areas clear when repainting.
- **Perspective and edges.** Fitted standard pads vary from about 178 to 218 wide and 92 to 116 high, against fixed 186 × 96. Foreground pad 8 is oversized. The projection is broadly plausible but inconsistent with a fixed orthographic grid. Neither board edges nor the perimeter clip the nine study buildings. Outer plots 9 and 10 have only 11 logical pixels of horizontal footprint clearance to the canvas. The mobile viewer scrolls within the board. R14's existing top smoke cutoff remains a source issue.
- **Correction brief.** Preserve the perimeter and light direction. Remove the old rims, then re-form the pads against the owner registration template and footprint exclusion mask. Use 270 × 140 at ID 0 and 186 × 96 elsewhere. Use the approved centers as targets, not a single global shift. Keep rocks, vegetation, hard snow banks and permanent paths outside the masks. Request an exact 2400 × 1580 master. Verify registration within one logical pixel before proceeding.

## Transfer and quality

Actual cold response body bytes on opening the nine-building study from an already authenticated shell, including the initial inspector. The preview server counted WebP and SVG response bodies separately from JS, CSS, API traffic and HTTP headers. Edge Chromium and Firefox used separate fresh contexts. Reloading and reopening the trial used the same context and cache.

| Device density | WebP plate | Plate bytes | Sprite bytes | Total city artwork | Warm body bytes |
| --- | --- | ---: | ---: | ---: | ---: |
| 1× | 1200 × 790 | 412,202 | 337,140 | 749,342 | 0 |
| 2× | 1546 × 1017 | 612,532 | 1,112,102 | 1,724,634 | 0 |

Warm visits produced 12 conditional 304 responses each. Header traffic remains. Both totals fit the provisional 2 MiB initial city budget, with 372,518 bytes remaining at 2×. No revised budget proposed. Recheck with the corrected master and twelve occupied plots.

WebP Q90 with smart chroma subsampling measured 38.40 dB and 38.85 dB RGB PSNR against the corresponding uncompressed export rasters. Snow grain, rock edges and tree silhouettes remained legible at board scale. Close inspection can show softened fine detail. The source already has displaced snow diamonds. Compression did not create that defect.

## Reproduction and evidence

Use the [isolated UI-02 stack](ui-02-report.md) and [UI-03A inputs](ui-03a-report.md). With the owner PNG in place, run node tools/ui01/terrain.mjs, pnpm --dir apps/web build:city-trial and node tools/ui01/city-trial.mjs. The [browser suite](../../tools/ui01/city-trial.mjs) creates a disposable account on the isolated stack. All screenshots remain under output/playwright/ui-03b1. Each filename combines engine, width, language, world and view.

| Actual browser capture | Local filename |
| --- | --- |
| Clean board only | chromium-1672-pl-Nordhafen-plate.png |
| Clean in shell | chromium-1672-pl-Nordhafen-clean.png |
| Footprints, anchors, IDs and rings | chromium-1672-pl-Nordhafen-registration-rings.png |
| Nine sprites | chromium-1672-pl-Nordhafen-buildings.png |
| Nine sprites with rings | chromium-1672-pl-Nordhafen-rings.png |
| Full HD CSS viewport at 2×, selected steelworks | firefox-1920-en-Nordhafen-steelworks.png |
| Empty and locked | chromium-1672-pl-Nordhafen-empty.png and chromium-1672-pl-Nordhafen-locked.png |
| Mobile | firefox-390-pl-Nordhafen-study.png |

Five authenticated cases cover Edge 1672×941 PL on v31 and foundation, Edge 1280×800 EN, Firefox 1920×1080 EN and Firefox 390×844 PL. Checks include anchor centers, all twelve pin selections, nine sprites, overlap order, independent road and ring controls, procedural toggle, mobile recentering, live flags, keyboard activation, return to the original plot grid and no POST during inspection. These are desktop browser viewport simulations.

pnpm test passed 18 tooling and 17 frontend tests. pnpm typecheck, pnpm build and the trial production build passed. Existing Vite warnings remain. The normal distribution scan found no city trial chunk, building or terrain files, or trial entry strings. No changes to the Game Shell, functional city screen, catalogs, API, anchors, sprite metadata or gameplay. Stop for owner review before further migration.
