# UI-03B.2 · Terrain v2 validation

**GO for owner approval of v2 as the city background.** The nine-building study fits the existing perspective without shifting any structure. The plate has continuous snow, no repeated plot clearings, permanent roads or heat rings. Retain the 2 MiB limit. This decision covers the terrain candidate only. Distribution rights and full UI-03 migration remain separate gates.

## Input and integration

The source is design/references/city_terrain_base_v2.png, 3,383,814 bytes, opaque 8-bit sRGB PNG, 1546 × 1017. SHA-256 is 13ccd82dfed8eafc01ed3789e173733719d1655e014fb96e5cfdd8b15c5c4f77. The [v1 input](ui-03b1-report.md) retains SHA-256 422e61954a160ed9450665070a5e4d50501ea04c2c0f97880b3f5c36f7ee61d1. Both hashes were checked before and after preparation. [Exporter](../../tools/ui01/terrain.mjs) and [provenance](../../assets/manifest.json) reproduce both plates. Original PNGs, local WebPs and captures are excluded from Git.

The [trial](../../apps/web/src/city-trial/Trial.tsx) defaults to v2 and allows a v1 comparison or procedural fallback. The board remains 1200 × 790 logical units. Proportional Q90 WebP exports fit within the requested dimensions without enlargement. The browser centers the image with object-fit cover and trims less than one logical pixel per horizontal edge. No coordinate correction, painted foundation or local distortion was used. The high-density candidate retains source detail, about 1.29 physical pixels per reference pixel. A true 2400 × 1580 master would provide more detail at 2×.

## Layer order and comparison

1. Base plate or fallback gradient.
2. Optional schematic SVG road guides.
3. Independently toggled SVG heat ellipses.
4. Subtle foundation paths and distinct open and locked outlines from [anchors.json](../../apps/web/src/city-trial/anchors.json).
5. Shared CSS contact shadow beneath occupied sprite lots.
6. Original R9–R17 images sorted by ground depth with unchanged pivots and scales.
7. HTML selection targets and pointer-transparent SVG corner highlights above the sprites.
8. Numbered pins and status labels above selection.

The clean view omits all geometry and structures. The road lines are development guides only and may cross plots. Production routing must respect the footprint mask. V1 had visible light pads 24–40 logical pixels above their intended anchors. V2 eliminates those competing edges. Comparing identical browser views showed no need for a plate shift or a stronger shadow. Applying the v1 clearing detector to continuous snow would measure unrelated snow texture, so only v1 uses that detector.

## Inspection by server ID

Registration uses IDs 0–11. Player pins use 1–12. All twelve positions were inspected on the registration overlay and checked within 0.1 logical pixel in the browser. No tree trunks, large rocks or perimeter clipping were visible inside the masks. The nine occupied rows refer to the labeled art study. Live server state was checked separately.

| ID | Study | Visual assessment |
| ---: | --- | --- |
| 0 | Generator | Base rests on snow. No second diamond or halo. Front layer wins the headquarters overlap. |
| 1 | Command center | Ground plane reads clearly behind the generator. Number remains selectable. |
| 2 | Steelworks | Snow meets the base without the displaced v1 edge. Chimneys clear the rear plots. |
| 3 | Refinery | Unobstructed foundation. Right-hand towers remain within the board. |
| 4 | Coal mine | Slight snow ridging under the plot. The perimeter trees remain outside it. |
| 5 | Oil derrick | Clear snow and consistent scale. No cliff contact. |
| 6 | Workshop | Low base sits naturally over a shallow snow drift. No distinct bare strip. |
| 7 | Greenhouse | Small dark stones inside the diamond read as ground texture. The larger rock lies outside the lower-right edge. Recheck with future low bases. |
| 8 | Iron mine | Rough snow near the front edge. No overlap with perimeter trees or clipping. |
| 9 | Empty | Light rubble near the left point. The outcrop is outside the mask. Verify future sprite overhang with the 11-unit side margin. |
| 10 | Locked | Right point clears the forest. Dashed outline, lock label and pin remain accessible with the same 11-unit margin. |
| 11 | Locked | Upper snowfield is open. No trees enter the mask and the pin clears the rear structures. |

No visible floating buildings or significant compression blocks at the tested scales. Small dark snow ridges remain, particularly on 7 and 9. The original R14 smoke cutoff is still visible at close inspection. The terrain does not introduce this source limitation.

## Browser measurements

Response body bytes on initial trial entry from the authenticated shell. Includes the selected generator inspector and nine-sprite study. Excludes HTTP headers, shell assets already loaded, scripts, API traffic and subsequent comparisons. Fresh contexts used the default v2 plate only. After reload the preview server returned 12 conditional 304 responses per warm case with zero artwork body bytes.

| Density | V2 raster | Terrain | Sprites | V2 total | Same v1 study | Warm |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1× | 1200 × 789 | 354,116 | 337,140 | 691,256 | 749,342 | 0 |
| 2× | 1546 × 1017 | 517,810 | 1,112,102 | 1,629,912 | 1,724,634 | 0 |

High density leaves 467,240 bytes under 2,097,152. Recheck before adding permanent roads or displaying twelve occupied plots. RGB PSNR against the corresponding pre-compression raster was 39.61 dB at 1× and 40.08 dB at 2×. Fine snow detail can soften on high-density screens. No budget increase is needed.

## Reproduction and tests

Use [UI-02 isolated world setup](ui-02-report.md) and the private inputs. Run node tools/ui01/prepare.mjs, node tools/ui01/city-art.mjs and node tools/ui01/terrain.mjs in sequence from root. The full preparation reproduced the registry hash. The v1 alignment CSV and original geometry remained unchanged.

- pnpm test passed 18 tooling and 17 frontend tests. Static catalog checks cover all 31 versions.
- pnpm typecheck, pnpm build, pnpm --dir apps/web build:showcase and pnpm --dir apps/web build:city-trial passed. Ordinary dist scan found no trial chunks, terrain or building exports.
- node tools/ui01/verify.mjs passed eight showcase cases. node tools/ui01/shell.mjs passed eight production shell journeys. Existing Vite warnings and socket resets at preview teardown remain.
- node tools/ui01/city-trial.mjs passed five authenticated cases on two catalogs. Edge 1672×941 PL covered Nordhafen v31 and Winterhold foundation. Edge 1280×800 EN, Firefox 1920×1080 EN and Firefox 390×844 PL covered v31. Verified density choice, budget, cold and warm cache, layer toggles, all plot selections, overlap, mobile recentering, live flags, original city return and no trial POST. These are desktop browser viewport simulations.
- Isolated iwui02 services were stopped. The normal multiplayer services remained running. No edits to gameplay, server definitions, contracts, Game Shell, functional city screen or anchor files.

## Private evidence

Local captures are under output/playwright/ui-03b2. For matched comparisons use chromium-1672-pl-Nordhafen- or firefox-1920-en-Nordhafen- followed by the suffix below and .png.

| Suffix | Evidence |
| --- | --- |
| plate, clean | Browser-rendered terrain alone and within the shell |
| v1-registration, registration, registration-rings | Matched registration overlays and heat boundaries |
| v1-buildings, buildings | Same nine placements on both plates |
| rings, roads | Each independent guide layer |
| study, steelworks | Selected generator and steelworks with details |
| empty, locked, live | Plot states and server-backed city |

Mobile evidence uses firefox-390-pl-Nordhafen-study.png. Keep all evidence local. Await owner approval.
