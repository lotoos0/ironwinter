# Provisional balance baseline
All numbers are hypotheses. Default season 120 days, world 256x256, 64 regions, 500 player target, alliance cap 50, building level cap 20, commander cap 50. Initial city: 12 plots, generator and command center level 1, 100 population, 60 workforce, 5000 coal, 3000 steel, 2000 food, 1000 fuel, 1000 ore, 500 oil, 200 components, 500 credits. Starter protection 72 real hours public, recovery protection 24 real hours after qualifying heavy defeat, configurable. Outpost cap min(10, floor(command_center_level/2)); unlock first at level 2.
Example rates per simulation hour: coal mine 250 coal; iron mine 120 ore; oil derrick 100 oil; greenhouse 100 food; refinery 100 oil → 80 fuel; steelworks 100 ore + 50 coal → 80 steel; workshop 40 steel → 10 components. Base food upkeep 0.2 per civilian/hour. Capacity 20000 per resource initially. Level scaling: cost ×1.55^(level−1), duration ×1.35^(level−1), output ×1.25^(level−1), rounded explicitly. Generator coal/hour = round(60 × power_setting^1.35 × (1+abs(outdoor_temp)/50)); setting 1–5 unlocked by level. Indoor temperature baseline outdoor + 20×setting − 15×(ring−1), plus insulation; tune to ensure viable starter. Production multiplier bounded 0–1 by workforce, heat, power, condition; emergency reserves target 24 real hours at configured speed. At x5/x10 scale production and consumption together, not only benefits. Test offline survivability and avoid punitive overnight loops.
Combat starting formula: per-stack attack × count × counter × terrain × weather × supply × commander; armor mitigation bounded 0.15–1 using penetration/armor ratio; allocate damage by eligible target weights; convert damage to casualties with carried fractional HP within battle. Simultaneous rounds, cap 12, retreat below 25% morale; no eligible targets yields stalemate. Seeded variance ±5%. Example Bulwark HP420, soft65, hard110, armor80, penetration90, speed24, frost55, fuel8/hour, cost steel850 fuel120 components45, 4 manpower, 1800 seconds. All other stats must be authored and simulated before release.
Victory weights: territory 30%, strategic sites 25%, military 20%, economy 15%, research 10%. Normalize against explicit season targets rather than raw incompatible units; cap each category. Holding points time-weighted; exclude collusive trades and repeated low-risk farming. Use simulation sweeps for faction parity, counter diversity, resource sinks, progression, comeback viability, x1/x5/x10, dynamic NPC encounters and lone-player PvE progression on a multiplayer server. Full civilization-AI balance is post-release. Record seeds, distributions and changes; do not claim balanced without evidence.

## Multiplayer v31 scoring

### Season-length competition

Four ordinary accounts joined at the start of successive phases. Each paid
for one coal mine. The fourth entrant also paid for a greenhouse six game
hours after joining. All dates use simulation time. The table shows final
scores in join order, independent of how tied cities sort by ID.

| Days | Speed | Seed | Awakening | Expansion | Resource Wars | Final Winter |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 90 | 1 | 46 | 30 | 30 | 30 | 60 |
| 120 | 5 | 1213 | 30 | 30 | 30 | 60 |
| 180 | 10 | 9157 | 30 | 30 | 30 | 60 |

The late entrant passed three inactive rivals. This checks late entry and
consistent scoring, without estimating the chance of beating active rivals.
In the 120-day world two alliances tied at 60 before the greenhouse. The
southern pair finished ahead 90 to 60. Leaving after archival preserved both
team totals. All four accounts read the same final tables. Only the three
highest ranked cities received medals. Ties use the existing city ID order.

The 120-day paid deposit route on seed 1213 yielded 1,125 holding points
at day 46, 2,225 at day 90 and 2,500 at day 101. The archive at day 120
still held 2,500. A single early deposit can therefore exhaust the entire
holdings category before the end. Separately, a successful raid defense
on seed 46 unlocked its quest once and left the city at 30 construction
points. A raid defense does not count as a victorious expedition.

### Recovery from food shortages

On seed 1213 at x5, four rotations placed each faction once at each spawn.
After a paid coal mine and 90 unattended simulation days, every city had
20 residents and no food. On day 90 each player prioritized heating, food
and construction, enabled automation at setting 1 with one hour of reserve
and paid for a greenhouse. By day 120 all 16 cities had 100 residents,
1,000 stability, 700 morale and 60 points without grants.

| Spawn | Black Oil food | Food for each of the other three factions |
| --- | ---: | ---: |
| 48, 8 | 11264.103 | 14169.518 |
| 128, 48 | 5681.537 | 8414.332 |
| 188, 88 | 19138.251 | 19919.999 |
| 188, 218 | 7827.235 | 11286.879 |

Black Oil averaged 18.4% less stored food on this map. The largest relative
gap was 32.5% at (128, 48). This route exercises the approved insulation
penalty but does not measure fuel savings, production bonuses in other
industries or armor. Keep the approved parameters pending broader evidence.
See [the 16 observations](balance/M9-final-winter-recovery.json).

### Category targets

Each city can earn 10,000 points. Multiply the capped progress of each category (0 to 100) by its percentage weight. Store the resulting integer contributions in the breakdown so they sum exactly to the displayed score. Use identical calculations for live and archived results. Alliance totals sum the weighted contributions of eligible cities.

| Category | Progress target | Points at cap |
| --- | --- | --- |
| Territory | 10 outposts | 3000 |
| Strategic holdings | 100 completed deposit outpost-days | 2500 |
| Military | 10 distinct camps defeated | 2000 |
| Economy | 50 completed construction jobs | 1500 |
| Research | 20 completed research jobs | 1000 |

Previous catalogs keep their original scoring. A single construction contributes 30 points and a distinct expedition victory contributes 200 on v31. This verifies the weight arithmetic independently of faction parity or the long-run distribution of winners.

### Active alliance competition

Three 120-day public-mode worlds used x5, seeds 46, 1213 and 9157. Four ordinary accounts joined each world. The faction order rotated one position between maps. Both alliances paid for construction in every phase. The fixture controlled initial seed, elapsed time and remembered contact for invitations. It gave no city free resources or construction progress.

| Sample day | North | South | Orders beyond the common build |
| ---: | ---: | ---: | --- |
| 0.5 | 120 | 120 | None |
| 15.5 | 210 | 180 | One additional northern housing plot |
| 45.5 | 270 | 300 | Two additional southern housing plots |
| 90.5 | 390 | 360 | Two northern housing upgrades |
| 120 | 390 | 360 | Frozen results |

All three maps produced the same sequence. Each city built a coal mine, greenhouse, housing, iron mine and barracks. Additional orders drove both changes of leader. This checks access to the build path and score conservation across phases. It cannot estimate faction win rates under adaptive human play.

### Black Oil fuel and armor

The v31 operating refinery fixture produced 10% more fuel over a quarter of a game hour than Iron Rail under the same conditions. A supply crawler consumed 1.350 instead of 1.500 fuel per game hour, both stationed and in the scout quote. The quoted rate is distinct from the total cost of a route.

The combat comparison used frozen plains, three defending Bulwarks and 5, 6, 7, 15 or 30 attacking Iron Grenadiers. For each strength and temperature, seeds 0 through 99 were played once with neutral defenders and once with the Black Oil combat profile. Across these 1,000 pairs the bonus lowered aggregate first-round incoming damage by about 9.2%. At six grenadiers the outcomes were particularly sensitive to armor.

| Temperature | Defending profile | Wins | Draws | Losses |
| ---: | --- | ---: | ---: | ---: |
| −20 °C | Neutral | 0 | 10 | 90 |
| −20 °C | Black Oil | 10 | 90 | 0 |
| −60 °C | Neutral | 0 | 90 | 10 |
| −60 °C | Black Oil | 0 | 100 | 0 |

At 30 attackers neither profile won a battle. The benefits were situational. These matched encounters cannot establish an exchange rate between combat outcomes and lower food reserves. No faction parameters changed.

V31 baseline on a manual development clock, seed 46 and 120 days. Each of four factions ran once at each fixed speed (12 independent worlds). All 12 completed paid construction, recruitment, scouting, a victorious expedition and quest claims. Each earned 30 economy and 200 military points with zero other categories. Public-mode paid construction separately earned 30 points at x1/90 days, x5/120 days and x10/180 days with accelerated elapsed time. These checks cover one opening route and exact score consistency. They do not measure faction win rates, late-season resource scarcity or recovery after losses.
