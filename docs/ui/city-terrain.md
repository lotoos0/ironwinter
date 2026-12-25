# UI-03B.2 · Terrain candidate and heat bands

The [v2 review](ui-03b2-report.md) proposes continuous snow as the production background. The trial defaults to the owner PNG's private WebP exports. The previous plate is available for comparison. The procedural gradient remains a development fallback. Do not copy the v1 offsets into scene coordinates or bake plot clearings into future plates.

The board composites terrain, optional road guides, optional heat ellipses, foundation and state paths, ground contact shadows, depth-sorted sprites, selection corners and finally status labels. Terrain only hides every overlay. The road lines and annuli are schematic alignment guides. They do not define production paths. Use the same exclusion mask for all permanent road planning.

## Coordinate contract

[anchors.json](../../apps/web/src/city-trial/anchors.json) is the neutral 1200 × 790 coordinate space. Origin (600,415) is the generator pivot. Positive x points right and positive y toward the viewer. For local plot units u,v the projected coordinates are x = 600 + 93(u − v), y = 415 + 93 × 0.52(u + v). Store absolute ground anchors to avoid rounding drift. The nominal 96 px standard footprint height rounds the 96.72 px theoretical diagonal. Projected radius is hypot(x − 600, (y − 415) / 0.52). Use each ellipse as an outer center-membership boundary. The bands may pass under building edges.

| Server ring | Server plot numbers | Horizontal radius | Vertical radius |
| --- | --- | ---: | ---: |
| 1 | 0–3 | 278 | 144.56 |
| 2 | 4–7 | 452 | 235.04 |
| 3 | 8–11 | 556 | 289.12 |

These coordinates are presentational. [City service](../../apps/server/app/cities/service.py) creates twelve plots with fixed starting buildings on 0 and 1, then returns ring, building, level and unlock information. Unlock count is capped at twelve and follows six plus twice command level. New cities therefore expose eight open plots. Client labels add one to the number. Never calculate server heat, building eligibility or unlocks from position. The live trial reads the server flags. The art study alone uses the manifest's example placements and locks.

Render from back to front by increasing anchor y, then ascending plot number for equal rows. Terrain sits below the ground guides. Building images use anchor depth. Numbered HTML controls remain above all sprites, including the generator and headquarters overlap. Do not reorder selected buildings. Ground and pin highlights communicate selection. The scrollable board retains an 800 px minimum width. A narrow-layout selector recenters the board without changing plot IDs.

## Requirements for any higher-resolution replacement

- Supply registered 1200 × 790 and 2400 × 1580 sRGB terrain plates from the same camera. Provide a layered lossless master with additional bleed outside the crop for later framing. Keep the generator pivot and twelve anchor positions identical at both densities.
- Match R2's snowy industrial basin, distant tree line, subdued outer wall and packed snow. Keep the center and every diamond clear, with low contrast under buildings. Use the same light direction as R4. Maintain continuous ground behind all buildings, even the generator.
- Provide separate layers for the background, roads and perimeter if possible. Route permanent paths between foundations using the actual diamonds as an exclusion mask. The temporary radial guides are not approved road centerlines. Avoid tall foreground objects that intercept outer plots. No baked buildings, contact shadows, furnace glow, labels, rails of UI, levels, selection outlines, heat effects or lock symbols.
- Deliver a separate registration proof with projected pivots and ellipses. Verify the plate on a board of exactly 1200 × 790 before scaling. Target at most one design pixel of registration error. Test the default empty city, all twelve occupied slots, and the nine-sprite study. Compare selection and contact shadows against both empty snow and busy road edges.
- The provisional initial city art budget is 2 MiB. The high-density trial requested 1,112,102 bytes of building files over its inspection sequence. This leaves less than 1 MiB for terrain and additional building requests at similar density. Re-measure with the actual plate and twelve occupied slots before approving the production split.
