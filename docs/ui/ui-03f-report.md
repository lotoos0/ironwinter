# UI-03F · City infrastructure polish

**Status:** Implemented on `codex/ui-01`. **Awaiting owner visual approval** before any production city migration.

**Scope boundary:** Isolated city-trial renderer only. Gameplay, server API, production city, anchors, sprite metadata, artwork files and registration geometry are unchanged.

## Changes implemented

### Road-to-building connections

- Route rendering now ends spurs at the **foundation edge** facing the approach direction, using per-building footprint dimensions from the existing sprite registry rather than plot anchor centres.
- `paths.json` waypoints were adjusted for gentler spur angles and clearer links toward outer-ring plots (including 5–8), without adding junctions or changing graph reachability.
- The two main loop segments are drawn **lighter, narrower and with short dashes** so they read less like a uniform oval track while spurs stay more visible.

### Foundation snow and contact shadows

- Snow (`blend`) and shadow (`contact`) deposits use slightly stronger opacity, an extra mid-gradient stop and a few more particles, still elliptical around the registered base rather than diamond outlines.
- Canvas layer opacity was raised modestly in CSS (`blend` 0.96, `contact` 0.84).

### Selected-building visibility

- Integrated mode adds a restrained warm frame (`::before`) around the selected lot and strengthens the existing gold-tinted image filter (brightness and soft shadow, not a full halo).
- The plot diamond outline uses a slightly warmer stroke and marginally thicker dash pattern.

### Regression protection

- `tools/ui01/city-trial.mjs` now runs **heating rings on and off** for Original 12, New buildings I and New buildings II in buildings view with full ground layers, including `checkGround()` each time.
- A desktop check confirms the selected building image uses the enhanced filter with rings on or off.

## Visual comparison (words only)

Compared with the UI-03E baseline at normal desktop zoom:

- **Roads:** Spurs visibly reach closer to occupied foundations; outer-ring plots show clearer gravel approaches. The main loop is less dominant but still continuous.
- **Snow and shadows:** Rim deposits and underside shading are easier to see without harsh outlines or obvious diamond masks in the art view.
- **Selection:** The active building is readable from the sprite treatment and warm frame, not only the numbered pin.
- **Rings:** All three study compositions remain legible with rings enabled; selection contrast was checked with rings on.

Local before/after board captures are in `output/ui-03f-review/` and the owner review set in the private agent store folder `ironwinter-ui-03f-2026-12-23`.

## Tests and results

From repository root with isolated **iwui02** API on port 8193 and provisioned private art (107/107 verify):

| Command | Exit code |
| --- | ---: |
| `node --test tools/city-trial.test.mjs` | 0 |
| `pnpm test` | 0 |
| `pnpm typecheck` | 0 |
| `pnpm build` | 0 |
| `pnpm --dir apps/web build:city-trial` | 0 |
| `node tools/ui01/city-trial.mjs` | 0 |

**City-trial browser suite:** seven cases passed (Edge 1672 PL ×2 worlds, Edge 1280/768/390 EN or PL, Firefox 1920 EN, Firefox 390 PL).

**Initial trial artwork bodies (unchanged, no new images):**

| Density | UI-03E baseline | UI-03F |
| --- | ---: | ---: |
| 1× cold | 711,590 | 711,590 |
| 2× cold | 1,582,202 | 1,582,202 |
| Warm reload | 0 | 0 |

## Known limitations

- Access paths still approximate **foundation edges**, not illustrated doorways; exact entrance registration does not exist yet.
- Very small buildings on large footprints may still show modest approach length inside the masked base.
- Road guides (`Road guides` checkbox) still reflect the older diagnostic spokes, independent of ground-layer roads.
- Mobile captures depend on the same isolated stack; a separate 390×844 review frame was taken manually for the after set.

## Remaining risks

- Owner may want stronger or subtler selection emphasis after side-by-side review.
- Future footprint catalog changes will require spur endpoints to keep using registry dimensions (already the mechanism).

## Rollback

```sh
git revert <ui-03f-commit>
pnpm --dir apps/web build:city-trial
```

Restore only these paths if reverting manually: `GroundLayers.tsx`, `paths.json`, `trial.css`, `Trial.tsx`, `tools/ui01/city-trial.mjs`, and this report.

## Recommendation

**GO for owner visual approval** in the isolated trial, pending review of the private before/after screenshot pairs. Do not merge to `main` or activate in production city until approved.