# UI-03D · Building delivery specification

Terrain v2 is approved. The [v2 terrain check](ui-03b2-report.md) retains the UI-03A geometry below. All 24 supplied designs were reviewed against continuous snow. Never offset pivots to follow snow texture. Keep the low-opacity ground diamond and contact shading separate from source art. The shadow is enabled only on occupied lots with an available sprite. Selection corners draw above the image without promoting the selected building in the depth order. Inspect future low-profile bases on plots 7 and 9 against the local patches of rough snow.

This is a commissioning proposal based on R2 City View, R4 Steelworks and the R9–R17 trial. The approved visual direction is frozen industrial architecture, blue-grey snow, dark steel and localized warm working lights. Keep the approved generator and headquarters identities. No new artwork was commissioned in this trial.

## Geometry

- Compose in an orthographic three-quarter view. The proposed azimuth is 45° with elevation asin(0.52), approximately 31.3°. Align the visible front faces with the two ground axes, roughly ±27.5° from horizontal. Vertical edges stay vertical. No horizon, perspective convergence or camera roll. This is a target inferred from the references. The individual supplied PNGs do not establish an exact common camera.
- Use the [ground plan](city-terrain.md). One standard plot is one square in local world units. Its projected diagonals measure 186 × 96 design pixels. The center generator alone uses 270 × 140. This is a visual scale and has no gameplay distance or construction implications.
- Use the center of the base diamond as the pivot, never the center of the full image or the base of its frontmost step. Record normalized x and y within the trimmed, unpadded image. Position its top-left at anchor minus pivot multiplied by rendered size. Account for the export gutter on both axes. Preserve aspect ratio. Roofs, antennas and smoke may extend upward. Keep machinery and contact edges within the diamond. Target 125–190 design pixels of visible height for a standard building. Check any taller silhouette at plots 1, 4 and 11 before approval.
- At a 1200 px board width, the standard lot allows up to 186 px, or 270 px for R14. At 800 px it is 124 or 180 px. All scene geometry scales together. The inspector uses the same art contained in its own area. No stretching, mirroring or building-specific camera changes.

## Existing measurements

| Source | ID | Normalized pivot | Rendered width × height, rounded |
| --- | --- | --- | --- |
| R9 | oil_derrick | 0.51, 0.765 | 186 × 176 |
| R10 | steelworks | 0.50, 0.765 | 186 × 180 |
| R11 | coal_mine | 0.50, 0.765 | 186 × 178 |
| R12 | refinery | 0.50, 0.765 | 186 × 188 |
| R13 | greenhouse | 0.50, 0.69 | 186 × 128 |
| R14 | generator | 0.50, 0.70 | 270 × 184 |
| R15 | iron_mine | 0.50, 0.69 | 186 × 126 |
| R16 | workshop | 0.50, 0.69 | 186 × 132 |
| R17 | command_center | 0.50, 0.72 | 186 × 138 |
| R18 | warehouse | 0.50, 0.790625 | 178 × 130 |
| R19 | power_plant | 0.50, 0.79943 | 166 × 173 |
| R20 | guard_tower | 0.50, 0.86573 | 110 × 159 |
| R21 | heating_station | 0.50000, 0.77519 | 178 × 142 |
| R22 | housing | 0.50000, 0.77024 | 162 × 139 |
| R23 | barracks | 0.50000, 0.74042 | 174 × 131 |
| R24 | vehicle_factory | 0.50000, 0.82165 | 176 × 140 |
| R25 | artillery_foundry | 0.50000, 0.85654 | 168 × 160 |
| R26 | airfield | 0.50000, 0.83436 | 180 × 151 |
| R27 | fortification | 0.50000, 0.80512 | 172 × 113 |
| R28 | anti_air_battery | 0.50000, 0.80164 | 166 × 126 |
| R29 | bunker | 0.50000, 0.76801 | 154 × 103 |
| R30 | research_institute | 0.50000, 0.83183 | 168 × 149 |
| R31 | trading_post | 0.50000, 0.83403 | 174 × 145 |
| R32 | railway_station | 0.50000, 0.83122 | 180 × 136 |

These are measured trims and visually calibrated ground pivots. Confirm pivots against the clean terrain before final use. The generator's source smoke touches the top boundary. Transparent padding cannot restore missing smoke. Request an unclipped master if the edge remains visible on final terrain.

## File contract and acceptance

1. Supply a lossless sRGB RGBA master per ID, with at least 1024 px of usable width and preferably 1536 px. Leave clear alpha around all smoke, cables, snow and shadows. Include a separate alignment proof with base diamond and pivot, never baked into the master.
2. Keep cool upper-left illumination consistent across the set. Restrict baked occlusion to the structure and contact edge. Keep any cast shadow separate. The trial uses a shared soft ground shadow and a CSS silhouette shadow. Do not double the shadow against the final plate.
3. No labels, prices, levels, badges, surrounding lots, background sky, hard rectangular snow islands or embedded ground UI. Supply the neutral intact building first. Construction, repair and other overlays are a later review.
4. [Pillow exporter](../../tools/ui01/city_art.py) writes private 1536 px square normalized PNGs and tight Q90 runtime WebPs with alpha quality 100. Widths are 256 and 512 px, or 320 and 640 for the generator. Each gutter measures 1/64 of total width. See the [UI-03D report](ui-03d-report.md).
5. The [sprite manifest](../../apps/web/src/city-trial/sprites.json) records the source reference and path, original SHA-256 and size, trim rectangle [left, top, width, height], normalized pivot, footprint, render dimensions and per-file size, gutter and bytes. [Provenance](../../assets/manifest.json) records each derivative hash and rights status. For R18–R20, foundation is the measured base rectangle in source pixels. Scale from its width and use its center for the pivot. See [cleanup and front edge checks](ui-03c-report.md). Keep masters, sprites and screenshots private pending clearance.
6. Review both densities, edge halos against light and dark surfaces, base contacts, rear occlusion, smoke clearance, label hit areas and inspector legibility. Repeat tests with a tall neighbor on every side before approving the full set.
