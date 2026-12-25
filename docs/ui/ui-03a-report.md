# UI-03A · Isometric city trial

UI-02 was approved. This checkpoint stops before full UI-03. No server, API, construction, clock, authorization or plot rules changed.

## Review package

- [Sprite specification](city-sprite-standard.md) and [technical metadata](../../apps/web/src/city-trial/sprites.json)
- [Clean terrain brief and heat geometry](city-terrain.md) and [anchors and footprints](../../apps/web/src/city-trial/anchors.json)
- [Fifteen outstanding commissions](city-building-checklist.md)
- [Interactive view](../../apps/web/src/city-trial/Trial.tsx), [private exporter](../../tools/ui01/city-art.mjs) and [browser checks](../../tools/ui01/city-trial.mjs)

The trial borrows R2's radial composition, large generator and right inspector and R4's separate steelworks presentation. The terrain is an explicitly labeled temporary alignment diagram. No artwork was generated. The scene uses DOM buttons, layer ordering by ground depth, a noninteractive SVG ground and local WebPs from the owner's R9–R17 PNGs. No map engine or gameplay controls are simulated.

## Run locally

Prepare the approved UI-01.1 kit as described in its [report](ui-011-report.md). The nine original PNGs must be under design/references/build. Run these commands from the repository root.

```sh
node tools/ui01/city-art.mjs
pnpm --dir apps/web build:city-trial
```

Serve output/ui-03a-dist with the same API proxy and approved local origin as the test stack. Sign in, enter a city and use the UI-03A button above the original city screen. The default Art study is an explicitly labeled placement test showing nine buildings, an empty plot and two locked plots. Positions in this mode are independent of player progress. The surrounding HUD remains live. Live plots uses actual server data and the server's own unlock flags. Unsupported artwork uses translated text. A plot layout mismatch disables live preview. The inspector is read-only. Back to city restores the working city component. The trial remounts that component, so use it outside unfinished form edits.

The ordinary pnpm build excludes the trial entry, module, CSS and all building exports. A scan of dist/assets found no Trial chunk, UI-03A strings, trial-board styles or --city-- images. Rollback for review consists of serving the ordinary build. No data migration is needed.

## Evidence

- pnpm test passed 18 tooling cases and 17 frontend cases. Three new tests cover ring bounds and disjoint hit boxes, pivots and complete sprite placement, and both languages across the 31 catalog files. The first geometry test detected nine units of overlap with the central hit box. Moving the two lateral anchors 16 units outward fixed it without changing rings.
- pnpm typecheck, pnpm build and pnpm --dir apps/web build:city-trial passed. Existing Vite chunk warnings remain. All eight UI-02 shell journeys passed against the ordinary production build.
- node tools/ui01/city-trial.mjs passed five real authenticated views on the [isolated UI-02 stack](ui-02-report.md). Edge 1672×941 PL covered multiplayer-1 and foundation-1. Firefox 1920×1080 EN, Edge 1280×800 EN and Firefox 390×844 PL covered multiplayer-1. This is static compatibility coverage for all catalogs and browser coverage of two versions.
- The script registered a disposable player and founded two cities through the actual shell. It selected all twelve numbered controls per case, checked each center against the manifest within 0.1 design pixel, checked the generator over the headquarters, selected the steelworks through its image, exercised lock and vacancy states, verified live unlock flags, keyboard activation, narrow-board recentering and restoration of all twelve original plot buttons. No POST occurred during trial interactions. The isolated stack was stopped after testing.
- Local full-page browser captures are in output/playwright/ui-03a. Names combine engine, width, language, world and study, steelworks, empty, locked or live. The 27 WebPs total 3,832,620 bytes across all sizes. Browser Resource Timing reported 337,140 bytes of building files in the 1× sequence and 1,112,102 bytes at 2×, excluding the existing shell. These figures include inspector use and are not an estimate of final city terrain cost.

## Decision requested

Review the scale, manually calibrated pivots and visual hierarchy. The generator smoke touches its source boundary. Ground shadows are provisional. The full city remains dependent on a clean plate, missing buildings, adverse overlap checks with all twelve plots occupied, physical phone checks and eventual rights approval. The phone trial uses local scrolling and a plot selector. It does not implement the final interaction layout. Keep images and captures private. Approve a clean plate and a small proof batch before ordering the remaining set. Full UI-03 requires separate approval.
