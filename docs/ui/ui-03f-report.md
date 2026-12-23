# UI-03F · City infrastructure polish

**Status:** Corrective pass on `codex/ui-01` after the review of `636aac9`. **Awaiting owner visual approval** before any production city migration.

**Scope boundary:** Isolated city-trial renderer only. Gameplay, server API, production city, anchors, sprite metadata, artwork files and registration geometry are unchanged.

## What changed

### Road-to-building connections

The rejected build masked every plot with a fixed diamond. On plots 05, 06, 07 and 08 the last approach waypoints sat inside or on that diamond, so the spur was erased before the building. Plots 10 and 11 ended almost at the plot centre, and plot 12 doubled back through `[740,228]` then `[701,249]`.

The network mask now cuts the road with the building sprite itself, plus a 1 px dilation, and keeps only a small inner diamond clear at the foundation centre. Empty plots still reserve the full diamond. Approach waypoints were moved so each spur reaches the painted base. Snow along those approaches is cleared so the track stays visible up to the artwork.

### Main loop

The two loop routes keep the same junctions. Course wander and uneven wear break the even oval. The loop stays thinner and lighter than the buildings.

### Selection

The screen-aligned `::before` rectangle is gone in the integrated view. The selected plot draws a warm isometric diamond under the sprites (`z-index: 100`). Corner marks use `pathLength="100"` and dash period 25 (`7 18`, offset `3.5`), which divides evenly across the four corners. Keyboard focus remains the white pin outline.

### Regression checks

`tools/ui01/city-trial.mjs` checks that each occupied plot has a visible approach whose road pixels meet the painted foundation, in all three compositions with rings on and off. A road pixel buried under blend snow does not count. The selection check requires the isometric rim, no rectangular frame, and a dash period that divides the path length.

## What I saw

Opened the eight review captures once: Original 12, New buildings I and New buildings II full boards with rings off; New buildings I with rings on; plot 06 selected with rings off and on; and the 390 px pair.

- **Roads:** On all three compositions each plot has a short track that meets the building artwork or the snow at its base. Plots 05–08 show a spur into the foundation. Plots 10 and 11 meet the side of the building. Plot 12 runs up to the tower without the earlier backtrack. No clear strip of open snow remains between a track and its building. Pins sit on several approaches and hide a short piece of the track.
- **Loop:** The main road is still a closed ring. The course and the worn patches are uneven, and the track stays subordinate to the buildings.
- **Selection:** Plot 06 shows a warm isometric highlight along the foundation, with corner marks, and no screen-aligned rectangle. The highlight stays readable with rings on. The road still meets the oil-derrick base in both crops.
- **390 px:** Before and after use English, New buildings II, rings on, plot 01 selected, and the same scroll. The before board, from the 9626361 build, shows tracks stopping short of several buildings. The after board shows those tracks meeting the buildings.

## Tests

| Command | Exit | Result |
| --- | ---: | --- |
| `node --test tools/city-trial.test.mjs` | 0 | 6 passed, 0 failed |
| `pnpm typecheck` | 0 | passed |
| `pnpm build` | 0 | passed |
| `pnpm --dir apps/web build:city-trial` | 0 | passed |
| `node tools/ui01/city-trial.mjs` | 0 | 7 browser cases passed; cold artwork bodies 711,590 and 1,582,202 bytes |

The new approach and selection checks failed on `636aac9` and passed on this tree. No check failed during the STANDARD run.

## Known limitations

- Approaches meet the painted foundation. They do not aim at a doorway, because the sprites have no registered entrance.
- The main loop is still recognisably a ring.
- Pins cover part of the track where they sit on the approach.
- Road guides still show the older diagnostic spokes.

## Rollback

```sh
git revert <ui-03f-commit>
pnpm --dir apps/web build:city-trial
```

## Recommendation

**GO for owner visual approval** in the isolated trial. Do not merge to `main` or move this into the production city until that review.
