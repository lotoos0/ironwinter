# M6 air logistics acceptance

Air logistics is under verification; neither M6 nor IRONWINTER1.0 is accepted by this document. The current default remains civic-progression-1. These checks use the existing immutable rail-1/catalog-v20 aircraft and shared mission/market services, without changing catalog values or creating a new transport framework.

## Verified kernel

- test_air_travel.py covers all four authored aircraft: Scout Balloon, Frosthawk, Storm Bomber and Iron Zeppelin. All-air routes have actual adjacent steps and ignore ground terrain costs. Real cargo capacity, fuel rates and exact continuous supply consumption remain enforced across arbitrary worker boundaries.
- Aircraft cannot travel with empty fuel. Return plans are physical one-way routes with frozen dispatch modifiers. Mixed air/ground armies retain ground terrain and slowest-unit rules.
- Initial local kernel run: six cases passed. Combined Docker normal-delivery and existing travel regression subsequently passed ten cases in32.89seconds, with the existing Starlette/AnyIO deprecation warning.

## Normal acquisition and intercity delivery

test_air_intercity.py creates a normal public rail-1 world through an administrator, then joins two ordinary Foundry players. The isolated test harness controls only its world clock; there are no resource/unit/research/observation grants, fabricated armies, relocated settlements or cheap content overrides.

The seller develops real extraction, food, steel/components, research, oil/refining and all12 city plots. Field Optics and Recon Aeronautics are paid and completed through actual research jobs; a real Airfield trains a paid Scout Balloon, which is transferred into a field army. The buyer maintains normal coal/food production and an operating Trading Post. A physical flight delivers1000milli steel, returns home and lets the seller claim750milli credits. Repeated dispatch with the same key returns the original receipt; goods remain undelivered before actual arrival.

The returned aircraft then performs another paid delivery which is recalled after a real outward step. Actual boundary processing settles750milli buyer refund and physically returns1000milli steel to the seller without changing the settlement receipt. A third paid flight uses one explicit isolated starvation boundary; real worker attrition destroys the aircraft, refunds the undelivered750milli payment and creates exactly one casualty despite repeated processing. This boundary does not represent normal survival balance or legal interception.

Initial exact-source Docker suite: test_air_intercity.py, test_air_travel.py, test_travel.py, test_market_api.py and test_market_shipments.py:23passed77.80seconds, existing Starlette/AnyIO warning only. The later two-case normal-progression suite passed65.14seconds after adding the partial-loss branch: a normally paid second balloon is transferred into the carrier army; an explicit starvation boundary causes one real casualty, reduces capacity and abandons actual excess cargo. Of20000milli steel,13003arrive;15000milli payment becomes9752seller credits and5248buyer refund. Subsequent loss of the remaining balloon on return does not reverse delivered goods or settled payment. No fixture writes a fabricated surviving cargo amount or unit count. Ruff, helper node --check and git diff --check passed. Production source/content/schema/UI are unchanged; no unrelated frontend build is claimed.

## Real two-session browser verification

On2026-12-01, ordinary seller/buyer sessions on the isolated localhost5173/8000 test runtime used retained normal world c9a29a57-1144-4cf0-8119-4328bb0a0ded. All resources, research, buildings and the Scout Balloon came from the paid progression above. Only the test world's paused harness clock advanced; no grants, relocated settlements or substituted API bodies were used.

- English actual offer/buy/quote/dispatch:4steel at0.5credits/unit, order4c88d51f-e352-4718-bd78-ee79dee76065, mission12704a4e-16cc-5f06-acab-d1299bfc3a33. At real step19/tile187,58 the buyer still showed0received. Actual next arrival delivered4000milli steel; seller collected exactly2000milli credits through UI and further collection was disabled. The balloon completed40physical steps and returned home.
- Polish actual offer/buy/quote/dispatch/recall:3steel at0.5credits/unit, order82178959-e799-41ab-8ca1-4f3a843ff3c1, mission9151aa84-c398-59ea-b34a-1d8c7fdff526. After step3, the actual Recall control recorded a pending turn; no refund existed before the next tile boundary. Turning home preserved all3000milli cargo and settled1500milli buyer refund/0seller payment/0delivered. Buyer collected exactly1500through UI. Actual return completed4legs and the Polish mission card displayed3steel returned to the seller. Final SQL confirmed both claim totals and completed missions.
- Polish quote/map and Polish/English market cards at390x844 had no horizontal overflow; final checks required one main landmark and disabled repeated collection. Saved screenshots under ignored output/playwright; buyer delivery/refund cards inspected visually.
- Permanent tools/browser/market-lazy-recovery.js interrupted the real Market module transport, required the market fallback, verified City still available, then reloaded and required the real market overview. Actual Vite result: status passed, abortedModules1. Its compiled-asset matcher exists but was not separately exercised in this air slice. No mocked balances or mutated server response bodies.

Initial favicon404/session401 and deliberate module-abort errors are distinguished from successful gameplay; no clean-console claim. Temporary browser sessions, source API and Vite were stopped before further gameplay DB testing. Main localhost8080 runtime/data/default were untouched.

## Remaining gates

The finite air delivery/recall/loss slice above is verified locally. It does not prove all-faction/speed balance, protected interception, field resupply, release load or complete1.0 acceptance. M6 remains open for its remaining requirements. Preserve the reusable existing services and all retained worlds.
