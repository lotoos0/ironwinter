# UI-03E · City ground integration

**Recommendation — GO for visual review of the trial.** The owner accepted UI-03D visually and technically. UI-03F remains on hold. No changes to the production city, Game Shell, gameplay, server, terrain, sprites or registration.

## Design

The isolated trial keeps terrain v2 and all 24 registered sprites. Three transparent 1200 × 790 Canvas 2D layers share the established DOM board. Each is pointer-transparent and scales with the board. The order is terrain, roads, local snow, contact shading, diagnostic SVG and plot states, depth-sorted sprites, selection and labels. Fully occupied sites no longer receive a translucent diamond or the old whole-sprite cast shadow in the new view. Selected buildings retain a narrow interaction highlight.

- **Road network.** A loop connects the approaches around the central cluster. Short branches lead to the plots, with a north–south access route at the Generator. A purely radial design would squeeze roads between large sites. For example, the horizontal separation of the Generator and Steelworks anchors is 235 units, just 7 more than their combined half widths. A literal heat ellipse intersects plots. The chosen bends follow the available corridors independently of debug geometry. Typed numeric endpoints reference existing plot IDs. The intermediate junctions and bends in [paths.json](../../apps/web/src/city-trial/paths.json) have no gameplay meaning.
- **Surface.** [GroundLayers.tsx](../../apps/web/src/city-trial/GroundLayers.tsx) interpolates projected routes, samples distance and track separation in the uncompressed plane, and draws layered translucent snow, gravel flecks, irregular shoulders and paired ruts. The road mask cuts out occupied bases and reserves the entire vacant or locked diamond. A smaller occupied base allows a longer driveway inside the lot. Roads reflect potential access even when a lot is locked.
- **Ground contact.** The renderer derives a visual base from registered logical width, pivot-to-front distance and footprint limits. It uses no source alpha silhouette or canvas padding to cast shadows. Soft, overlapping deposits around the ground pivot follow a slightly irregular contour. A small lower-right offset approximates light from the upper left. Local snow uses separate pale and cool deposits. Seeds vary by plot. Empty sites have neither treatment.
- **Cost.** No new images, libraries, animation or network dependencies. The three RGBA backing surfaces represent roughly 10.85 MiB of raw pixels together, excluding browser overhead. A fixed logical resolution bounds memory at high density. Ground passes rerun on mount or occupancy changes, independently of selection. Fine gravel can appear softer when enlarged.

## Review and reproduction

Build the isolated renderer with `pnpm --dir apps/web build:city-trial`. Use the existing isolated iwui02 API on port 8193. Run `node tools/ui01/city-trial.mjs` and `node tools/ui01/shell.mjs` sequentially on port 4188. The shell harness needs its isolated operator credential. Do not use the main multiplayer database.

In the art study, select Original 12, New buildings I or New buildings II. **UI-03D · Before** restores the prior ground treatment. **All layers** enables all three passes. Individual checkboxes isolate roads, foundation snow and shadows. Clearing all checkboxes gives bare terrain under the buildings. Terrain-only and registration views suppress these passes. Heat rings, diagnostic spokes, procedural fallback, legacy terrain, vacant plots and live inspection remain available.

Private captures live under `output/playwright/ui-03e/`. For direct comparison use the prefix `chromium-1672-pl-Nordhafen-`, the composition `original`, `batch1` or `batch2`, and the suffix `-before.png`, `-shadows.png`, `-roads.png`, `-snow.png` or `-after.png`. The original comparison uses the unlabelled buildings view. Both other sets retain the inspector. Use `rings.png` with the same original layout. Mobile uses the existing scrollable board. The production rights restriction remains in force.

## Validation

The topology test checks reachability from the Generator and rejects orphan junctions. Browser checks read the three rendered layers, verify nonempty pixels, transparent occupied centers and clear vacant interiors, and exercise independent switches. These are geometric checks. The artistic assessment still requires owner review. The visible bases are approximations, so road endpoints do not track individual illustrated doorways. No separate texture commission is needed for this trial.

| Trial entry | Terrain bytes | Sprite bytes | Cold total | Warm body bytes | 2 MiB limit |
| --- | ---: | ---: | ---: | ---: | --- |
| Standard | 354116 | 357474 | 711590 | 0 | Pass |
| High density | 517810 | 1064392 | 1582202 | 0 | Pass |

The isolated server counted image response bodies after entering the trial through initial decode and after reload. Both totals match UI-03D. Measurements exclude HTTP headers, the already loaded shell, JavaScript execution, GPU memory and subsequent study switches. No frame-rate claim is implied.

- npm workspace commands via pnpm passed 21 tooling and 17 frontend tests, typecheck, production, trial and showcase builds. The private Pillow suite passed five cases. The production asset scan found no city trial code or artwork.
- Seven browser city cases passed. Edge 1672 PL used Nordhafen and Winterhold. Edge 1280 EN, 768 PL, 390 EN and Firefox 1920 EN and 390 PL used Nordhafen. The main desktop comparison covers three compositions and 120 additional placement clicks. Cases also exercise the original empty/locked study, read-only live inspection and return to the production city.
- Eight showcase and eight shell cases passed. Existing bundle warnings and intermittent WebSocket disconnect messages in the local preview proxy did not fail assertions.
