# M5 verification matrix — in progress

This is partial evidence, not milestone or IRONWINTER1.0 acceptance. The approved multiplayer-only scope and all remaining M5–M10 requirements remain active.

| Requirement | Current evidence | Remaining scope |
| --- | --- | --- |
| Random candidates and special commanders | Deterministic owner/world/rotation candidates; paid ordinary recruitment; special Legendary/Mythic content and durable research/returned-PvE gates; actual earned Legendary recruit/assignment in PL/EN UI, rollback/concurrency tests | Positive end-to-end Mythic progression and broader rarity balance |
| Levels, XP, skills, six attributes | Capped50-level progression, diminishing real battle XP, six learned attribute skills; actual earned139 XP/level2/skill in browser; all six attributes affect army/city rules | Broader progression/balance audit |
| One assignment at a time | Owned army/civic constraints, foreign-owner/world denial, real industrial/research role commands, deployed mutation lock | Protected capture and diplomacy integration in M7 |
| Equipment and crafting | Twelve real recipes/six slots; workshop and research gates, exact costs, conserved equip/replace/return; deterministic physical expedition item transport/return/loss and actual loot-to-equipment PL/EN journey | Special item progression, broader balance and seasonal reward consumer in M9 |
| Wounds/capture/recovery without permanent death | Real battle wounds and timed recovery via HTTP, pure/DB capture timer boundaries; progress/gear retained | Protected hostile capture/release gameplay in M7 |
| Battle snapshots and replay | Actual per-side factor/attributes/XP/wounds in private immutable effects; replay after growth/reassignment; no duplicate reward | Full release interaction/load/security gates |
| Frozen missions | Actual carrier quote/cost/time/cargo, recall/return and all deployed action denial; real browser scout/physical return with fixed modifiers | Logistics/rail dependencies in M6 |
| Research DAG and faction branches | Forty real technologies/six branches, actual prerequisites/unit unlocks/effects; independent institute queue and support posts | Broad tree/faction balance and full M5 acceptance audit |
| Faction strengths/tradeoffs | Real production/research/recruitment/fuel/mission/per-side combat; retained old reports replay | Iron Rail rail/trade consumers in M6, broad parity/comeback/offline measurements |
| PL/EN, responsive controls | Actual desktop/mobile recruit, three role types, six-slot crafting/equip/return, earned skill, recorded report/replay and locked deployment | Full release accessibility/content acceptance in M10 |

Regression journeys:
- On a390px Polish screen, garrison assignment and option use the same translated name as Military, not the stored English army label.
- Roster travel effects describe current commander contributions for new missions. Existing mission history still labels its immutable recorded total.
- Changing a research assignment settles past work without a new bonus, then changes remaining-work estimates and durable wake time at that exact timestamp.
- Both development browser worlds retain zero resource-grant ledger rows; ordinary construction/training/crafting/research commands plus audited GM time advance were used. The skills battle is an explicitly confirmed/audited development skirmish with real losses, not a production player-hostile route.

Commands, exact results, file scope, saved IDs, finite evidence limits and artifacts are recorded in PROGRESS.md.
