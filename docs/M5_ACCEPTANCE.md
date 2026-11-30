# M5 verification matrix — in progress

This is partial evidence, not milestone or IRONWINTER1.0 acceptance. The approved multiplayer-only scope and all remaining M5–M10 requirements remain active.

| Requirement | Current evidence | Remaining scope |
| --- | --- | --- |
| Random candidates and special commanders | Deterministic owner/world/rotation candidates; paid ordinary recruitment; special Legendary/Mythic content and durable research/returned-PvE gates; actual earned Legendary and Mythic recruit/assignment in PL/EN UI, rollback/concurrency tests | Four normal economy-to-Mythic HTTP paths at x10 and an additional earned Mythic PL/EN GUI journey passed; broader rarity/climate/offline balance remains |
| Levels, XP, skills, six attributes | Capped50-level progression, diminishing real battle XP, six learned attribute skills; actual earned139 XP/level2/skill in browser; all six attributes affect army/city rules | Broader progression/balance audit |
| One assignment at a time | Owned army/civic constraints, foreign-owner/world denial, real industrial/research role commands, deployed mutation lock | Protected capture and diplomacy integration in M7 |
| Equipment and crafting | Twelve real recipes/six slots; workshop and research gates, exact costs, conserved equip/replace/return; deterministic physical expedition item transport/return/loss and actual loot-to-equipment PL/EN journey | Broader gear balance and seasonal reward consumer in M9 |
| Wounds/capture/recovery without permanent death | Real battle wounds and timed recovery via HTTP, pure/DB capture timer boundaries; progress/gear retained | Protected hostile capture/release gameplay in M7 |
| Battle snapshots and replay | Actual per-side factor/attributes/XP/wounds in private immutable effects; replay after growth/reassignment; no duplicate reward | Full release interaction/load/security gates |
| Frozen missions | Actual carrier quote/cost/time/cargo, recall/return and all deployed action denial; real browser scout/physical return with fixed modifiers | Logistics/rail dependencies in M6 |
| Research DAG and faction branches | Forty real technologies/six branches, actual prerequisites/unit and building unlocks/effects; independent institute queue and support posts | Broad tree/faction balance and full M5 acceptance audit |
| Faction strengths/tradeoffs | Real production/research/recruitment/fuel/mission/per-side combat; retained old reports replay | Iron Rail rail/trade consumers in M6, broad parity/comeback/offline measurements |
| PL/EN, responsive controls | Actual desktop/mobile recruit, three role types, six-slot crafting/equip/return, earned skill, recorded report/replay and locked deployment | Full release accessibility/content acceptance in M10 |

Regression journeys:
- On a390px Polish screen, garrison assignment and option use the same translated name as Military, not the stored English army label.
- Roster travel effects describe current commander contributions for new missions. Existing mission history still labels its immutable recorded total.
- Changing a research assignment settles past work without a new bonus, then changes remaining-work estimates and durable wake time at that exact timestamp.
- Both development browser worlds retain zero resource-grant ledger rows; ordinary construction/training/crafting/research commands plus audited GM time advance were used. The skills battle is an explicitly confirmed/audited development skirmish with real losses, not a production player-hostile route.

Commands, exact results, file scope, saved IDs, finite evidence limits and artifacts are recorded in PROGRESS.md.

Measured normal Mythic progression: tests/test_m5_mythic_progression.py and balance/M5-mythic-progression.json cover all four factions at x10, seed46, with an explicit housing/industry/research/training schedule. No resource/unit/XP/research grants, no lowered costs, real taxes/production and real three-kind scout/victory/return rewards. Acquired Mythic starts level1/zero XP/empty gear, then equips an actually returned hardened rifle and takes an army role; old battles still replay. This finite schedule takes about244–297 simulation hours and does not certify every climate, x1/x5 full Mythic progression, complete DAG balance, raid defense or offline/comeback behavior. Minimum population is the minimum observed by the scenario's city reads, not a continuous-monitoring claim.

Specification audit follow-up (not deferred): GAME_MECHANICS.md explicitly requires research to unlock buildings as well as units. Addressed by building-research-1/catalog-v17: validated unlock_buildings, authoritative paid construction/upgrade gates, inspectable quote requirements and actual PL/EN study-to-operating-heating-station journey. Targeted x1/x5/x10 integration verifies active/cancelled/other-world denial, exact costs/idempotency and actual+15°C local heat. Existing worlds remain ungated. Current commander action rewards are wired to combat; audit relevant research/industrial-role progression against the same specification's action-XP requirement rather than treating battle-only evidence as complete civic progression. Protected capture, seasonal power reset and logistics consumers retain their documented later-milestone dependencies.
