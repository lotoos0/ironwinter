# UI-00 · Approved visual asset standard

**Status** — Approved for UI-01. **UI-03H (2026-12-24):** the owner approved commercial use of AI-generated artwork in IRONWINTER; `assets/manifest.json` records origin, approval date and OpenAI EU Terms basis. Regenerators still emit `internal-review` until a new hash is owner-approved. The Vite **art guard** blocks unapproved, changed or unregistered images from the normal build. It scans entire bundled JS/CSS text for static `data:` payloads (quoted or unquoted `url(…)` in CSS included), including case-insensitive raster base64 with optional parameters before `;base64`, and SVG with comma-separated or `;base64` forms. It skips only immediate `${…}` SVG templates in vendor code; runtime-built URIs and string-concatenated payloads are out of scope. Preserve kit paths under `apps/web/src/art/kit/runtime`. [Inventory](asset-inventory.md) records sources. Public deployment of the game remains a separate owner gate (in-game artwork is already approved).

## Ownership and delivery

Keep references outside the production bundle. Retain the owner's original names, source files and ZIP unchanged. Use the existing [assets/manifest.json](../../assets/manifest.json) as the provenance record. Add a validated export step only after approval. Keep large editable masters in controlled storage with checksums and immutable revision links. Supply only licensed, reviewed derivatives to Vite.

```text
design/references/                       owner-supplied direction, never bundled
design/masters/<family>/<id>/            approved editable source or pointer
assets/manifest.json                     provenance and rights, existing file
assets/specs/                            anchor, atlas and export specifications
apps/web/src/art/
  registry/                              typed lookup and generated import map
  shell/{brand,panels,headers,fonts}/
  icons/{navigation,actions,status,resources}/
  city/{ground,buildings,overlays}/
  world/{terrain,transitions,fog,markers,tracks}/
  military/{units,defenses,formations}/
  research/{branches,technologies}/
  society/{factions,commanders,equipment,skills,medals}/
  atlases/{city,world,military}/          generated image and frame metadata pairs
```

This placement lets the [web Docker build](../../apps/web/Dockerfile) copy runtime exports with the app. A future exporter must run before the web build or ship reviewed derivatives in the source tree. Root masters are outside the current web copy step. Exclude masters and references from build contexts where appropriate. Avoid a second physical copy of an icon used in two screens.

## Stable identity

- Logical key = family plus exact backend ID, e.g. `city/buildings/coal_mine`, `research/technologies/precision_tools` and `society/equipment/precision_tools`. Never key by translated text, array position, player name, display level or the filename of the source.
- Use lower-case ASCII directory names and catalog snake_case IDs. Export filenames use `<id>--<variant>--<width>w.<ext>`. A vector with no size variants uses `<id>.svg`. Examples include `coal_mine--base--512w.webp`, `coal_mine--base--1024w.webp`, `food--hud--64w.webp` and `world.svg`. These are examples, not current files.
- Keep state separate from identity. Use shared selection, lock, work, damage, repair and warning layers. Make distinct level variants only where reviewed art exists. Never fabricate new upgrade stages from a mockup.
- Registry lookup must accept only known keys. Permit explicit theme or catalog overrides while retaining a shared baseline. Use Vite output fingerprints for cache invalidation. Do not copy the full art library for each world version. Keep art revisions independent of immutable game catalog hashes.
- Missing art keeps the translated name, current accessible control and existing procedural treatment. Missing rights or unresolved references block that artwork from release. No generated stand-in images.

## Rights and manifest

Preserve the current version-1 fields `id`, `path`, `provenance`, `license` and `attribution`. Propose a backward-compatible sidecar or validated migration for the following metadata before expanding the schema.

| Record | Required evidence |
| --- | --- |
| Identity | Family, catalog ID, variant, applicable versions, source revision, runtime paths |
| Origin | Source path or immutable URI, SHA-256, creator or provider, acquisition date, approval and permission for derivatives and distribution |
| Creation | Editing history, export preset and tool version. For generated art include available tool, model, date, generation parameters and human review. Flag unknowns explicitly |
| Render | Pixel dimensions, alpha, color profile, intended CSS size, logical bounds, normalized foot anchor, hit polygon, shadow extent, atlas page and frame if used |
| Review | Owner, review date, status, attribution placement, light/dark background checks, target size and locales checked |

Require a documented right to use each derivative, font, insignia and portrait. A reference image, an untracked local file or a draft README alone does not establish a distribution license. Keep unapproved items out of export. Do not commit credentials, private generation links or full-resolution owner references with a documentation change.

## Art direction and exports

Follow the selected snowy industrial look. Cool steel and deep blue frame warm lit structures, brass selection edges and furnace highlights. Use the [UI specification](../UI_UX.md) palette as the starting tokens. Deep Frost #10171E, Industrial Steel #1D2932, Gunmetal #344650, Aged Brass #D4B080, Furnace Orange #C66E3D and Glacial Blue #9CB8CC. Reconcile navigation gold #D9A328 with brass by role. Keep critical red and success green meaningful with text or symbols. Prefer CSS borders, gradients and scalable corners over stretched baked frames. Choose a licensed condensed heading face only after testing Polish diacritics. Keep tabular digits and a readable body face.

| Family | Proposed output | Acceptance at actual size |
| --- | --- | --- |
| Navigation and controls | Sanitized local inline SVG, 24-unit view box, currentColor, 20–24 CSS px | Remove scripts, external references and unsafe markup. Keep text labels and visible focus. Use a larger touch target |
| Resources | Eight independent transparent cuts, lossless WebP or PNG where sharper, 32/64/96 px | Check red vs black barrels, ore vs coal, gear teeth and coin edges at HUD size. Keep the amount and rate in HTML |
| City buildings | Trimmed sRGB alpha WebP, 256/512/1024 px where the original supports it | Match ground footprint, camera angle, lighting, contact shadow and snow. Store trim offsets. Inspect halos on snow and dark steel. Avoid upscaling |
| City plate and headers | Responsive WebP in separate desktop/mobile crops, optional AVIF after comparison | Preserve the center and panel safe areas. No legible baked text, permanent overlays or duplicate selectable structures |
| World layers | Seamless terrain, edge masks, fog and marker atlases. Start with pages no larger than 2048² | Two to four extruded pixels around frames, no texture bleeding at fractional zoom. Test corners, seams, memory and context recovery |
| Portraits, units, equipment and technology | Individual 64/128 px marks and larger detail art on demand | Consistent crop, silhouette and contrast. Do not infer identity or rarity from mockup text |

## Proposed delivery gates

1. Validate source and output checksums, unique paths on case-sensitive and insensitive filesystems, known families, dimensions, alpha, atlas bounds and rights records. Compare keys against each supported catalog and both locale dictionaries. Require an explicit accepted fallback for intentional omissions.
2. Load shell and current page only. Split city, world and detail art by screen. Do not prefetch the map or all portraits at login. Reserve image dimensions and keep the last valid view during loading. Retry failures without repeating game commands.
3. Approved cold initial UI artwork budgets are 300 KiB at 1× and 380 KiB at 2×, including icons. Use the approved UI-01.1 Q90 exports and immediate frost where visible. See the [game shell measurements](ui-02-report.md). The provisional first city artwork and first map viewport targets remain 2 MiB and 1.5 MiB, excluding existing JS. A decoded 2048² RGBA surface costs about 16 MiB before mipmaps. Track decoded and GPU memory separately.
4. Test cold and warm caches, missing textures, CSP, low bandwidth, account and world switching, keyboard access, zoom, reduced motion and high contrast. No remote dependency, disabled security policy, art-only status or invisible critical action. Record observed size, performance and accessibility findings per phase.
