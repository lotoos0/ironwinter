# UI-01 · Standalone design system review

UI-00 was approved. This checkpoint ends at the showcase. No game entry point imports these components. No new routes, server actions, API changes or gameplay changes were made.

## Baseline and boundary

Starting revision a8a061d. The [screen matrix](frontend-audit.md#screen-matrix) records navigation and workflows. The [action inventory](ui-01-api.csv) lists 124 operations on 112 paths from apps/web/openapi.json. Browser baseline coverage was the signed-out entry in Polish at 1440 × 900 and English at 390 × 844. Authenticated gameplay journeys were not replayed for this isolated change.

Both production game builds measured 1,638,663 bytes across 11 files. All ten hashed asset filenames and sizes matched. The default game build excludes gallery assets. The separate gallery entry emitted approximately 194.61 kB JS and 7.33 kB CSS before compression. Source PNGs, documentation, previews and masters remain in the local archive.

## Reproduce from the repository root

Use the project's existing web dependencies, Node, npm, tar, Edge and Playwright Firefox. Place the original IRONWINTER_UI_Asset_Kit_Production_v1.0.zip, the R8 PNG and the ironwinter-navigation directory under design/references as listed in the [inventory](asset-inventory.md). Public source control excludes artwork and screenshots. The gallery requires these owner inputs. The game does not.

```sh
npm ci --prefix tools/ui01
node tools/ui01/prepare.mjs
pnpm --dir apps/web build:showcase
node tools/ui01/verify.mjs
pnpm --dir apps/web showcase
```

Open /showcase.html or /showcase.html?lang=en. The gallery uses only local state and the published v31 starting quantities in whole units. No session or live balances are used. Select navigation items to update the selection sample, switch tabs with arrows, Home or End, and cycle or reset the slot previews.

[Components and tokens](../../apps/web/src/design-system) include PanelFrame, NavigationButton, PrimaryActionButton, PanelTabs, ItemSlot, ResourceContainer, FrostOverlay, Branding and ResourceIcon. Segoe UI and Bahnschrift use system fallbacks. No fonts are redistributed. [Preparation](../../tools/ui01/prepare.mjs) checks the ZIP and R8 digests, preserves kit paths, validates WebPs, derives seven slice rules and checks paired state geometry. The ten SVG masks inherit current color. R8 uses separate row gutters and transparent padding at 32, 64 and 96 pixels. The [provenance registry](../../assets/manifest.json) records source and runtime hashes. Review regenerated changes before accepting a new kit.

## Evidence

- pnpm test passed 15 tooling and 17 web tests. pnpm typecheck, pnpm build and the separate showcase build passed. No frontend lint script is defined. Existing Vite chunk size and dependency directive warnings remain.
- [Browser regression](../../tools/ui01/verify.mjs) passed eight runs across Edge Chromium and Firefox. Each ran PL 1440 × 900 and EN 1920 × 1080 at 1× plus both languages at 390 × 844 at 2×. All 14 WebPs loaded on the initial view. All 48 served files matched the register. Tests checked transparent panel centers, repeated 256 px texture bands, noninteractive frost, state rectangles, keyboard focus, disabled/reset behavior, language switching and horizontal overflow. No axe violations on initial views. The primary button uses dark lettering for contrast on gold. The supplied active contours differ slightly, with no measured layout shift.
- Actual local captures are in output/playwright/ui-01. baseline-pl.png and baseline-en.png precede integration. Gallery names use chromium or firefox, width and language, with an additional -icons capture for the keyboard-selected tab. These are viewport simulations on desktop browsers. Physical phones, screen readers and GPU residency remain unverified.

## Budget and review gate

| Group | File bytes |
| --- | ---: |
| 14 kit WebPs | 1,859,910 |
| 10 navigation SVGs | 2,564 |
| 24 R8 WebPs across all densities | 78,212 |
| All exported artwork | 1,940,686 |

The kit alone costs 1,816.3 KiB, **1,616.3 KiB above** the provisional 200 KiB chrome limit. The decoded RGBA estimate is 9,977,920 bytes for the kit before GPU overhead. Export totals include alternate densities and are not a single navigation transfer measurement. City and map budgets are unchanged. Before shell integration, review smaller brand exports, decorative layer loading and compression with the owner. Recheck visual quality and actual transferred bytes. No budget increase is assumed.

Distribution rights for the kit, draft glyphs and resource sheet derivatives remain unresolved. Keep review output local. The owner assigned R14 to generator and R17 to command_center. Separate power_plant art is outstanding. The layered DOM city and incremental PixiJS map are approved directions only. Wait for explicit approval before UI-02 Game Shell.
