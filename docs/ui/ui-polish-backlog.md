# Final UI polish backlog

The owner accepted the listed limitations on the dates given. None blocked the acceptance of **UI-03H**, which is closed. On **2026-12-25** the owner confirmed POL-M01, POL-V04, POL-V05, POL-N01, POL-R01, POL-T01 and POL-T02 as MVP limitations when accepting [UI-03H](ui-03h-report.md). No backlog work begins without separate owner approval.

| ID | Area | Limitation | Source stage | Accepted on |
| --- | --- | --- | --- | --- |
| POL-M01 | Mobile and tablet | The board keeps an 800 px minimum width, so at 390 px the map is scrolled sideways. | UI-03G / UI-03G.1 | 2026-12-24 |
| POL-M02 | Mobile and tablet | Weather, season, population, workforce and storage stay visible on small screens, so the map starts about halfway down the first screen (measured board top 495–497 px at 390, 528 px at 768) and panels need vertical scrolling. | UI-03G / UI-03G.1 | 2026-12-24 |
| POL-M03 | Mobile and tablet | At 768 px the plot panel sits below the full-width map, not beside it. | UI-03G / UI-03G.1 | 2026-12-24 |
| POL-V01 | Visual | Each building has one sprite; level, damage and pause are shown by badges, and level 0 uses the existing sprite in a grey unlit treatment with scaffolding. | UI-03G / UI-03G.1 | 2026-12-24 |
| POL-V02 | Visual | Below 1320 px the building status sits above the building; from 1320 px the long damage label wraps to two lines. | UI-03G / UI-03G.1 | 2026-12-24 |
| POL-V03 | Visual | Resource icons at costs and the locked-plot heading exist only in the new view; the classic screen keeps its old text and layout by design. | UI-03G / UI-03G.1 | 2026-12-24 |
| POL-V04 | Plot panel | At 1280 px in PL the cost row breaks “Komponenty” and splits amount values (e.g. 31) across two lines. | Pre–UI-03H | 2026-12-24 |
| POL-V05 | Visual | Buildings and terrain do not fully match visually. | UI-03H | 2026-12-25 |
| POL-N01 | No artwork | Without artwork, occupied plots show level and temperature on the map but not the building name. The name is in the plot panel and the accessible label. | UI-03H | 2026-12-25 |
| POL-R01 | View recovery | After a load failure, reopening the new view may need a page refresh in some browsers. It worked without one in Chrome and Edge, but not in Playwright's bundled Chromium. | UI-03H | 2026-12-25 |
| POL-T01 | Validation | Safari / WebKit has not been tested. | UI-03H | 2026-12-25 |
| POL-T02 | Validation | The `city-trial` build was checked only for start-up and diagnostics presence, not with the full regression suite. | UI-03H | 2026-12-25 |
| POL-F01 | Visual | Approaches meet the painted foundation. They do not aim at a doorway, because the sprites have no registered entrance. | UI-03F | 2026-12-23 |
| POL-F02 | Visual | The main loop is still recognisably a ring. | UI-03F | 2026-12-23 |
| POL-F03 | Visual | Pins cover part of the track where they sit on the approach. | UI-03F | 2026-12-23 |
| POL-F04 | Visual | Road guides still show the older diagnostic spokes. | UI-03F | 2026-12-23 |
| POL-F05 | Visual | The contact shadow darkens the last stretch of several approaches, most visibly at plots 10 and 11. | UI-03F | 2026-12-23 |
| POL-F06 | Visual | The approaches to plots 07 and 08 curve around the side of the building. | UI-03F | 2026-12-23 |
| POL-W01 | World generation | The server places small round, geometrically stepped frozen-plains clearings every 10 tiles, so every biome is perforated and long unbroken ranges cannot appear (re-confirmed in UI-04E.2 prototype review). A future version of world generation may improve this. The current geography is accepted by the owner for now; no server change is made. | UI-04E.0 / UI-04E.2 | 2026-12-30 |
| POL-W02 | World terrain visuals | Diagonal mountain ridges in `iron_mountains--base--1024.webp` visibly repeat across larger expanses at the 8-tile period. Recorded for future terrain polish; no new artwork generated in UI-04E.2. | UI-04E.2 | 2026-12-30 |

## Not polish

In-game artwork use is owner-approved (2026-12-24, manifest + [delivery standard](asset-standard.md)). **Public deployment** of the game still needs separate owner authorization. See [Asset and reference register](asset-inventory.md).