# UI-03D · Visual asset inventory

The [terrain validation](ui-03b2-report.md) covers two private owner PNGs under design/references, both 1546 × 1017 sRGB. city_terrain_base.png remains the v1 comparison. city_terrain_base_v2.png is the default trial plate with continuous snow. The registry tracks two derivatives per source under apps/web/src/city-trial/terrain. V2 Q90 exports are 1200 × 789 (354,116 bytes) and 1546 × 1017 (517,810 bytes). The procedural fallback has no image dependency. These exports are excluded from Git and ordinary production builds.

The [expanded city trial](ui-03d-report.md) registers 48 private derivatives from R9–R32 to the registry. See the [sprite metadata](../../apps/web/src/city-trial/sprites.json) and [commission checklist](city-building-checklist.md). **UI-03H:** when the local pack is present, approved city files may ship in the normal build; without them the city stays playable with text labels. The art guard enforces manifest hashes.

The [performance checkpoint](ui-011-report.md) supersedes the initial runtime counts. The 14 original kit files now supply 21 review derivatives. Seven sliced files are shared and seven other images have two density choices. Together with 10 navigation masks and 24 resource images the registry covers 55 local review files.

Baseline `83176c7` plus the owner's local `design/references/` drop. [Screen inventory](frontend-audit.md) · [Delivery standard](asset-standard.md) · [Plan](ui-roadmap.md)

## UI-01 package

[Review report](ui-01-report.md) · [Kit metadata](../../apps/web/src/art/kit/ui_assets.json). The owner archive adds 14 originals, 14 cleaned masters and 14 runtime WebPs covering two brand marks, seven sliced controls and frames, three frost layers, one slot and one texture. The 10 supplied navigation SVGs and 24 R8 derivatives complete the gallery. Source, preview and reference files stay outside the bundle. **2026-12-24:** owner-approved commercial in-game use is recorded in the manifest (AI-generated / OpenAI ChatGPT). No separate recorded doubt covers a shipped file; reference PNGs under `design/references/` are not bundled. **Public deployment** of the game still needs separate owner authorization (not a second artwork approval).

## Coverage and method

Read [v31](../../game-data/catalog-v31.json) and compared the union of IDs in all 31 catalog files for buildings, starting resources, military units, research technologies and factions. No additional IDs in those sets appeared in earlier files. Both labels for every row come from [locales.json](../../apps/web/src/locales.json). This is a union for art planning. Each world's frozen catalog, prerequisites and player visibility still determine what can be displayed.

| Family | Implemented | Supplied candidates | Open work |
| --- | ---: | --- | --- |
| City buildings | 24 | 24 assigned | 0 without dedicated art |
| Stored resources | 8 | 8 on one sheet | 24 WebP exports verified in the showcase |
| Military units | 29 | 0 individual | 29 distinct unit marks or illustrations |
| Technologies | 40 | 0 individual | 40 node identities across 6 branches |
| Factions | 4 | 0 identified | 4 distinct crests |
| Navigation | 12 game states plus auth | 10 draft glyphs | Map 8 to pages, 2 to nested tasks. Four page glyphs missing |
| Screen compositions | 7 PNG references | 6 primary views and 1 detail | Rebuild interactively, extend the visual language to other states |

A candidate is a visual match only. The existing [manifest](../../assets/manifest.json) retains three prior works alongside the review files. All 29 supplied files were local and untracked at audit time. Paths below are relative to `design/references/`. No original is moved or published by this audit.

## PNG register

| Ref | Source | Pixels | Observed role and required interpretation |
| --- | --- | --- | --- |
| R1 | `badania.png` | 1672×941 | Research graph, branch strip, selected node, queue dock |
| R2 | `City_view.png` | 1672×941 | Radial city, focal furnace, snow rim, right inspector, bottom tools |
| R3 | `Handel i logistyka w IRONWINTER.png` | 1672×941 | Market table, selected shipment, transport summary, dispatch dock |
| R4 | `Huta Stali w Nordviku.png` | 1672×941 | Steelworks modal with art, level delta, costs and action |
| R5 | `Nordvik_ Mapa Zamarzniętej Pustki.png` | 1671×941 | Snowfield, mountains, routes, sites, filters and scale |
| R6 | `Panel Armii Północnej w Nordvik.png` | 1672×941 | Roster, composition, readiness and command tray |
| R7 | `Panel dowódców IRONWINTER w zimowej bazie.png` | 1671×941 | Officer roster, portrait, skills and equipment |
| R8 | `Realistyczne ikony surowców przemysłowych i skarbów.png` | 1774×887 | Transparent resource sheet, two rows of four |
| R9 | `build/Izometryczna platforma wydobycia ropy w śniegu.png` | 1254×1254 | Pumpjack and tanks |
| R10 | `build/steelworks.png` | 1254×1254 | Furnaces and chimneys |
| R11 | `build/Pyszna kopalnia węgla pod śniegiem.png` | 1254×1254 | Dark coal piles and headframe |
| R12 | `build/Zaśnieżona rafineria przemysłowa w izometrii.png` | 1254×1254 | Processing towers and oil tanks |
| R13 | `build/Zimowa dieslowska szklarnia przemysłowa.png` | 1254×1254 | Lit glass growing hall |
| R14 | `build/Zimowa elektrownia z neonowym reaktorem.png` | 1536×1024 | Power complex with strong central furnace silhouette |
| R15 | `build/Zimowa kopalnia żelaza przemysłowego.png` | 1254×1254 | Iron ore heaps and excavator |
| R16 | `build/Zimowy warsztat mechaniczny w stylu dieselpunk.png` | 1254×1254 | Machine workshop |
| R17 | `build/command_center.png` | 1536×1024 | Military headquarters with radio tower |
| R18 | warehouse.png | 1254×1254 | Warehouse |
| R19 | power_plant.png | 1254×1254 | Power Plant |
| R20 | guard_tower.png | 1254×1254 | Guard Tower |
| R21 | heating_station.png | 1254×1254 | heating station |
| R22 | housing.png | 1254×1254 | housing |
| R23 | barracks.png | 1254×1254 | barracks |
| R24 | vehicle_factory.png | 1254×1254 | vehicle factory |
| R25 | artillery_foundry.png | 1254×1254 | artillery foundry |
| R26 | airfield.png | 1254×1254 | airfield |
| R27 | fortification.png | 1254×1254 | fortification |
| R28 | anti_air_battery.png | 1254×1254 | anti air battery |
| R29 | bunker.png | 1254×1254 | bunker |
| R30 | research_institute.png | 1254×1254 | research institute |
| R31 | trading_post.png | 1254×1254 | trading post |
| R32 | railway_station.png | 1254×1254 | railway station |

R1–R7 contain flattened Polish text, sample balances, names, icons and chrome. Use the compositions as visual direction only. R8–R32 have alpha and transparent corners. Smoke reaches the upper boundary of R14. Check edge pixels, shadows and base alignment at delivery scale. R14 and R17 have wider canvases than the other buildings.

## Buildings

Source `buildings`. R4 supplies a detail composition, not a second standalone steelworks. The four IDs in `military.defenses` are already included in these 24.

| ID | English | Polish | Art assignment |
| --- | --- | --- | --- |
| `generator` | Central Generator | Generator Centralny | R14 · owner approved |
| `command_center` | Command Center | Centrum Dowodzenia | R17 · owner approved |
| `coal_mine` | Coal Mine | Kopalnia Węgla | R11 · direct |
| `iron_mine` | Iron Mine | Kopalnia Żelaza | R15 · direct |
| `greenhouse` | Greenhouse | Szklarnia | R13 · direct |
| `warehouse` | Warehouse | Magazyn | R18 · owner approved |
| `oil_derrick` | Oil Derrick | Szyb naftowy | R9 · direct |
| `steelworks` | Steelworks | Huta | R10 · direct |
| `refinery` | Refinery | Rafineria | R12 · direct |
| `workshop` | Workshop | Warsztat | R16 · direct |
| `power_plant` | Power Plant | Elektrownia | R19 · owner approved |
| `heating_station` | Heating Station | Stacja grzewcza | R21 · supplied |
| `housing` | Housing | Domy | R22 · supplied |
| `barracks` | Barracks | Koszary | R23 · supplied |
| `vehicle_factory` | Vehicle Factory | Fabryka pojazdów | R24 · supplied |
| `artillery_foundry` | Artillery Foundry | Odlewnia artylerii | R25 · supplied |
| `airfield` | Airfield | Lotnisko | R26 · supplied |
| `fortification` | Fortification | Umocnienia | R27 · supplied |
| `guard_tower` | Guard Tower | Wieża strażnicza | R20 · owner approved |
| `anti_air_battery` | Anti-Air Battery | Bateria przeciwlotnicza | R28 · supplied |
| `bunker` | Bunker | Bunkier | R29 · supplied |
| `research_institute` | Research Institute | Instytut badawczy | R30 · supplied |
| `trading_post` | Trading Post | Punkt Handlowy | R31 · supplied |
| `railway_station` | Railway Station | Stacja kolejowa | R32 · supplied |

Reserve the city's center for the fixed `generator`. The owner assigned R14 to the generator and R17 to the command center. Keep separate art for heat, power and command. No complete empty, locked, building, damage, repair or upgrade overlay set was supplied. Prefer shared state overlays and live level text.

## Stored resources

Source `starting_resources`, quantity scale 1,000. R8 rows A and B run left to right. The sheet dimensions do not divide evenly into a 4×2 grid. Measure each alpha island and include the wheat and loose coins.

| ID | English | Polish | R8 cut |
| --- | --- | --- | --- |
| `coal` | Coal | Węgiel | A1 · black rock |
| `oil` | Crude oil | Ropa naftowa | A4 · black drum |
| `ore` | Iron ore | Ruda żelaza | A2 · iron-rich rock |
| `steel` | Steel | Stal | A3 · ingots |
| `fuel` | Fuel | Paliwo | B1 · red drum |
| `food` | Food | Żywność | B2 · wheat crate |
| `components` | Components | Komponenty | B3 · gear crate |
| `credits` | Credits | Kredyty | B4 · coins |

There is one credits balance. Do not infer a second currency from the gold bars, star or plus button. Population, workers, heat, power, morale and stability are separate metrics requiring their own symbols. The red drum is fuel and the black drum is crude oil.

## Military

Source `military.units`. Every row needs independent artwork. R3 and R6 show scale and composition only. Facility is the catalog training facility. A dash in the faction column means no explicit unit faction field restriction, not immediate availability.

| ID | English | Polish | Facility | Movement | Faction |
| --- | --- | --- | --- | --- | --- |
| `frost_riflemen` | Frost Riflemen | Mroźni strzelcy | `barracks` | land | — |
| `heavy_gunners` | Heavy Gunners | Ciężcy strzelcy | `barracks` | land | — |
| `ember_troopers` | Ember Troopers | Żołnierze żaru | `barracks` | land | — |
| `iron_grenadiers` | Iron Grenadiers | Żelaźni grenadierzy | `barracks` | land | — |
| `whiteguard` | Whiteguard | Biała gwardia | `barracks` | land | — |
| `snowcrawler` | Snowcrawler | Śnieżny pełzacz | `vehicle_factory` | land | — |
| `iron_carrier` | Iron Carrier | Żelazny transporter | `vehicle_factory` | land | — |
| `bulwark` | Bulwark | Bastion | `vehicle_factory` | land | — |
| `mammoth` | Mammoth | Mamut | `vehicle_factory` | land | — |
| `field_howitzer` | Field Howitzer | Haubica polowa | `artillery_foundry` | land | — |
| `siege_mortar` | Siege Mortar | Moździerz oblężniczy | `artillery_foundry` | land | — |
| `thunder_battery` | Thunder Battery | Bateria gromu | `artillery_foundry` | land | — |
| `colossus` | Colossus | Kolos | `artillery_foundry` | land | — |
| `scout_balloon` | Scout Balloon | Balon zwiadowczy | `airfield` | air | — |
| `frosthawk` | Frosthawk | Mroźny jastrząb | `airfield` | air | — |
| `storm_bomber` | Storm Bomber | Bombowiec burzy | `airfield` | air | — |
| `iron_zeppelin` | Iron Zeppelin | Żelazny sterowiec | `airfield` | air | — |
| `supply_crawler` | Supply Crawler | Pełzacz zaopatrzenia | `vehicle_factory` | land | — |
| `fuel_carrier` | Fuel Carrier | Transporter paliwa | `vehicle_factory` | land | — |
| `mobile_workshop` | Mobile Workshop | Warsztat mobilny | `vehicle_factory` | land | — |
| `thermal_carrier` | Thermal Carrier | Transporter termiczny | `vehicle_factory` | land | — |
| `freight_train` | Freight Train | Pociąg towarowy | `vehicle_factory` | rail | — |
| `armored_train` | Armored Train | Pociąg pancerny | `vehicle_factory` | rail | — |
| `rail_artillery` | Rail Artillery | Artyleria kolejowa | `vehicle_factory` | rail | — |
| `iron_fortress` | Iron Fortress | Żelazna forteca | `vehicle_factory` | rail | — |
| `leviathan` | Leviathan | Lewiatan | `vehicle_factory` | land | black_oil |
| `dreadnought_train` | Dreadnought Train | Pociąg Dreadnought | `vehicle_factory` | rail | iron_rail |
| `flame_sentinel` | Flame Sentinel | Strażnik płomienia | `barracks` | land | eternal_flame |
| `atlas_automaton` | Atlas Automaton | Automat Atlas | `vehicle_factory` | land | foundry |

## Technologies

Source `research.technologies`. R1 is layout guidance. No separate node icons were supplied. Preserve branch and dependency data, including cross-branch edges. A dash describes the absence of a direct technology dependency only. Facility level, faction, stock, queue and other server checks remain authoritative.

| ID | English | Polish | Branch | Requires | Faction |
| --- | --- | --- | --- | --- | --- |
| `coal_processing` | Coal processing | Przeróbka węgla | industrial | — | — |
| `ore_sorting` | Ore sorting | Sortowanie rudy | industrial | coal_processing | — |
| `steel_alloys` | Steel alloys | Stopy stali | industrial | ore_sorting | — |
| `precision_tools` | Precision tools | Narzędzia precyzyjne | science | steel_alloys | — |
| `oil_distillation` | Oil extraction | Wydobycie ropy | industrial | — | — |
| `synthetic_fuel` | Synthetic fuel | Paliwo syntetyczne | industrial | oil_distillation | — |
| `hydroponics` | Hydroponics | Hydroponika | science | — | — |
| `food_preservation` | Food preservation | Konserwacja żywności | science | hydroponics | — |
| `industrial_taxation` | Industrial administration | Administracja przemysłowa | science | precision_tools | — |
| `armored_chassis` | Heavy armored chassis | Ciężkie podwozie pancerne | military | steel_alloys | — |
| `advanced_gunnery` | Advanced gunnery | Zaawansowana artyleria | military | armored_chassis | — |
| `heavy_aviation` | Heavy aviation | Ciężkie lotnictwo | military | precision_tools | — |
| `consortium_engineering` | Consortium engineering | Inżynieria Konsorcjum | industrial | synthetic_fuel | black_oil |
| `federation_arsenal` | Federation arsenal | Arsenał Federacji | military | armored_chassis | iron_rail |
| `eternal_forge` | Eternal forge | Wieczna kuźnia | military | armored_chassis | eternal_flame |
| `directorate_automation` | Directorate automation | Automatyzacja Dyrektoriatu | science | precision_tools | foundry |
| `layered_insulation` | Layered insulation | Izolacja warstwowa | thermal | — | — |
| `generator_calibration` | Generator calibration | Kalibracja generatora | thermal | — | — |
| `sealed_mains` | Sealed boiler circuits | Szczelne obiegi kotłów | thermal | layered_insulation | — |
| `heat_recovery` | Heat recovery | Odzysk ciepła | thermal | generator_calibration | — |
| `thermal_mass` | Thermal mass | Masa termiczna | thermal | layered_insulation | — |
| `closed_cycle_heating` | Closed-cycle heating | Ogrzewanie w obiegu zamkniętym | thermal | heat_recovery, sealed_mains | — |
| `scientific_method` | Scientific method | Metoda naukowa | science | — | — |
| `parallel_analysis` | Parallel analysis | Analiza równoległa | science | scientific_method, precision_tools | — |
| `cargo_packing` | Cargo packing | Pakowanie ładunku | logistics | — | — |
| `reinforced_frames` | Reinforced cargo frames | Wzmocnione ramy ładunkowe | logistics | cargo_packing | — |
| `expedition_engines` | Expedition engines | Silniki ekspedycyjne | logistics | — | — |
| `winter_lubricants` | Winter lubricants | Smary zimowe | logistics | expedition_engines | — |
| `fuel_injection` | Fuel injection | Wtrysk paliwa | logistics | oil_distillation | — |
| `expedition_refining` | Expedition fuel refining | Rafinacja paliwa ekspedycyjnego | logistics | synthetic_fuel | — |
| `heated_transmissions` | Heated transmissions | Ogrzewane przekładnie | logistics | winter_lubricants | — |
| `supply_doctrine` | Supply doctrine | Doktryna zaopatrzenia | logistics | reinforced_frames, expedition_refining | — |
| `field_optics` | Field optics | Optyka polowa | intelligence | — | — |
| `recon_aeronautics` | Reconnaissance aeronautics | Aeronautyka zwiadowcza | intelligence | field_optics | — |
| `interceptor_radar` | Interceptor radar | Radar przechwytujący | intelligence | recon_aeronautics, precision_tools | — |
| `weather_recon` | Weather reconnaissance | Rozpoznanie pogodowe | intelligence | field_optics | — |
| `storm_navigation` | Storm navigation | Nawigacja burzowa | intelligence | weather_recon | — |
| `field_encryption` | Field encryption | Szyfrowanie polowe | intelligence | scientific_method | — |
| `long_range_radio` | Long-range radio | Radio dalekiego zasięgu | intelligence | field_optics | — |
| `telemetry_analysis` | Telemetry analysis | Analiza telemetrii | intelligence | long_range_radio, parallel_analysis | — |

## Factions

| ID | English | Polish | Exclusive technology | Exclusive unit |
| --- | --- | --- | --- | --- |
| `black_oil` | Black Oil Consortium | Konsorcjum Czarnej Ropy | `consortium_engineering` | `leviathan` |
| `iron_rail` | Iron Rail Federation | Federacja Żelaznych Kolei | `federation_arsenal` | `dreadnought_train` |
| `eternal_flame` | Order of the Eternal Flame | Zakon Wiecznego Płomienia | `eternal_forge` | `flame_sentinel` |
| `foundry` | Foundry Directorate | Dyrektoriat Odlewni | `directorate_automation` | `atlas_automaton` |

The repeated red shield and flag are embedded decoration. No individual faction badges, standalone masthead or approved portrait library were found.

## Navigation package

Reviewed all ten SVG sources and the README under `ironwinter-navigation/`. The ZIP contains the same eleven files byte for byte. Use a single reviewed source set. All use 24×24 view boxes, 1.7 stroke and currentColor. The README calls them drafts at 20–24 CSS px, with default #DCE5EB, active #D9A328 and disabled #63717C. Check contrast and accessible names in context.

| File stem | Existing destination |
| --- | --- |
| city | city |
| world | map, not the server list |
| armies | military |
| commanders | commanders |
| research | research |
| trade | market |
| alliance | diplomacy and nested Alliances |
| reports | reports |
| production | City production and survival controls, no standalone page |
| quests | Quests inside City on eligible worlds |

No matching page glyphs for `worlds`, `rail`, `chat` or `admin`. Other needs include language, identity, logout, close, warnings, locks, action states, map tools and accessible status markers.

## Additional art dependencies

- World map terrain from `exploration.travel_permille` needs six families, `frozen_plains`, `iron_mountains`, `dead_cities`, `black_forest`, `frozen_lakes`, `thermal_valleys`. Need terrain transitions, fog, visibility treatment, settlement, deposits, rail and mission markers. No separable R5 terrain layer.
- Outposts need logistics, military, mining, oil, research and thermal silhouettes. NPC markers cover raider_camp, abandoned_depot, automaton_site and industrial_colossus plus observed lifecycle states.
- Commander skills need warfare_training, engineering_training, logistics_training, leadership_training, survival_training and intelligence_training. Special IDs are hearthwarden and white_signal. R7 portraits are embedded.
- Equipment needs `field_rifle`, `engineers_tools`, `supply_radio`, `command_medal`, `winter_coat`, `survey_helmet`, `hardened_rifle`, `sealed_coat`, `field_relay`, `thermal_helmet`, `officers_medal`, `precision_tools`. Qualify `precision_tools` by family because it is also a technology.
- No separate city ground, heat rings, mountains, seasonal backdrops, UI frames, scalable panel textures, font files, unit thumbnails, medals or alert sprite set were found in the drop. Use CSS for scalable structural treatments where practical. The [screen matrix](frontend-audit.md#screen-matrix) covers missing layouts and reuse.
