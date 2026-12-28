# UI-01.1 · Asset performance review

The approved [UI-01 gallery](ui-01-report.md) at 2d76ac6 is the reference. Only showcase assets and their loading changed. The original owner ZIP, its lossless WebPs, PNG masters, R8 sheet, SVGs and original ui_assets.json remain intact. No shell, gameplay, API or game screen changes.

## Transfer and inventory

| Scope | Before | Selected | Reduction |
| --- | ---: | ---: | ---: |
| Whole artwork library, all densities | 1,940,686 B | 470,800 B | 75.7% |
| Kit alone, all densities | 1,859,910 B | 390,024 B | 79.0% |
| Cold artwork, desktop 1× | 1,919,160 B | 280,200 B | 85.4% |
| Cold artwork, desktop and mobile 2× | 1,931,460 B | 358,960 B | 81.4% |
| Cold complete showcase, 1× | 1,983,133 B | 344,290 B | 82.6% |
| Cold complete showcase, 2× | 1,995,433 B | 423,050 B | 78.8% |
| Warm artwork, both densities | 0 B | 0 B | unchanged |
| Warm complete showcase, both densities | 371 B | 371 B | unchanged |

[Measurements per visit](ui-011-transfer.csv) cover Edge Chromium and Firefox against Vite preview on loopback. Each browser context started empty, loaded the Polish showcase and then revisited with a changed document query and identical asset URLs. Initial view includes all automatic requests through network idle, before input or scrolling. Full-page screenshots followed sampling. Values count actual server HTTP response body bytes after compression, excluding headers, requests and transport framing. Warm runs still incurred 33–34 artwork validation responses (304) after optimization. Browser Resource Timing sometimes includes cached body size in Firefox, so the server count is authoritative here. This measures a local build and preview cache policy, not production CDN latency. Use versioned URLs before enabling long immutable caching.

The library counts 21 kit files, 10 SVGs (2,564 B) and 24 R8 exports (78,212 B) in the [provenance registry](../../assets/manifest.json). Count only referenced outputs, since local build folders may retain previous experiments. Downloads select 14 kit files per view. The hidden resource gallery now defers its 96 px previews until needed. Slot previews can still request individual large icons.

## Measured CSS dimensions and export choices

[Full pixel dimensions and byte counts](ui-011-variants.csv) include lossless WebP and lossy quality 80 and 90. Density 0 means one shared file. [Lower-resolution trial](ui-011-reduced.csv) includes alternate slice sizes. The [runtime manifest](../../apps/web/src/art/kit/exports.json) records selected dimensions, sizes and slice geometry. The original manifest continues to describe the input archive.

| Asset | Desktop 1440 × 900 | Mobile 390 × 844 | Selected raster or rule |
| --- | --- | --- | --- |
| Panel frame | 244×655, 1060×375, 398/365/265×264 | 367 wide, heights 474/607/264/210/249 | Shared 768×761 |
| Navigation default and active | 196×48 | 155×71 | Shared 768×166 |
| Tabs default and active | 504×48 | 157×48 | Shared 768×189 |
| Primary | 317×54 | 319×54 | Shared 768×167 |
| Resource container | 499×48 | 319×48 | Shared 512×119 |
| Slot | 48, 64, 96 square | Same | 96 and 192 square |
| Texture | 256 square repeated | Same | 256 and 512 square |
| Frost horizontal | About 148×18 per repeat | Same | 148×18 and 296×36 |
| Frost corner | 68×47 | Same | 68×47 and 136×94 |
| Frost vertical | About 16×351 per repeat | Same | 16×351 and 32×702 |
| Wordmark | 268×90 box, about 268×47 ink area | 211×70 box, about 211×37 ink area | 536×94 and 804×141 |
| Emblem | 128 square box | Same | 192×189 and 256×252 |
| All ten SVG masks | 24 square | Same | Unchanged vector files |
| All eight resource families | 32 square in list, 37/50/75 in slots, 96 in gallery | Same | Unchanged 32/64/96 variants |

The reduced Q90 trial saved the most but softened metallic corners and produced rough lettering. The selected exports keep all seven original slice grids and oversample the wordmark. For the selected dimensions the entire kit costs 1,482,214 B lossless, 291,594 B at Q80 and 390,024 B at Q90. Q90 retained more detail and reduced mean absolute screenshot error compared with Q80. The alpha plane of each selected file matches its resized input byte for byte. Frost accounts for 8,416 B at 1× or 24,630 B at 2×. These are upper bounds on first-view savings from deferral. It is visible immediately in the approved design. Delaying it risks a visible change and saves no bytes once displayed, so keep it eager on visible panels.

## Visual evidence and budget recommendation

In Edge desktop 1× the mean absolute channel difference from the approved capture was 2.588 for reduced Q90, 1.081 for full-slice Q80 and 0.924 for the selected Q90 on a 0–255 scale. Selected runs across both engines ranged from 0.832 to 0.962. At most 0.406% of channels changed by more than 20. Whole-frame statistics include unchanged pixels. Visual review also compared wordmark, rivets, frost and emblem details. Small grain and edge differences remain. All captures stay local under output/playwright/ui-011, named before, q90 (reduced trial), q80 or after, followed by engine, CSS width and density.

The existing 200 KiB target remains recorded. Selected kit transfer alone is 254.9/319.8 KiB at 1×/2×. Q80 brings full first-view art to 204.9/267.6 KiB. Recommend **300 KiB at 1× and 380 KiB at 2× for all initial UI artwork** including icons, measured against 273.6 and 350.5 KiB with about 8–10% headroom. Track the complete multi-density library separately at 459.8 KiB. These proposed limits await approval. Recheck once real shell usage is available.

## Reproduction and tests

Use the local inputs and dependencies listed in UI-01. Run from repository root. Preserve the baseline gallery build from 2d76ac6 as output/ui-011-before. Use separate build folders for trials. Every preparation replaces generated derivatives and metadata, so run the selected export last.

```sh
node tools/ui01/measure.mjs before ui-011-before
node tools/ui01/prepare.mjs --reduced --compare
pnpm --dir apps/web exec vite build --mode showcase --outDir ../../output/ui-011-reduced
node tools/ui01/measure.mjs q90 ui-011-reduced
node tools/ui01/prepare.mjs --q80
pnpm --dir apps/web exec vite build --mode showcase --outDir ../../output/ui-011-q80
node tools/ui01/measure.mjs q80 ui-011-q80
node tools/ui01/prepare.mjs --compare
pnpm --dir apps/web build:showcase
node tools/ui01/measure.mjs after
node tools/ui01/report.mjs
node tools/ui01/verify.mjs
pnpm test
pnpm typecheck
pnpm build
```

All eight original responsive PL/EN browser cases passed with density selection, deferred preview checks, tab image decoding, served hashes, focus, axe, state geometry, transparency and texture repeat checks. All 15 tooling and 17 web tests passed. Type checking and both builds passed. The game build remains 1,638,663 B with prior Vite warnings. No physical device testing or rights clearance is implied. Artwork and screenshots stay local. UI-02 remains gated.
