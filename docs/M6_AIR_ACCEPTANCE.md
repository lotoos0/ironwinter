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

Final exact-source Docker suite: test_air_intercity.py, test_air_travel.py, test_travel.py, test_market_api.py and test_market_shipments.py:23passed77.80seconds, existing Starlette/AnyIO warning only. Ruff and git diff --check passed. No production code, content, schema or UI changed in this verification slice, so no unrelated new frontend build or browser acceptance is claimed.

## Remaining gates

Actual two-session PL/EN browser dispatch, flight status, return/recall, failure recovery and responsive review remain required. Aircraft-specific partial loss/destruction and conserved settlement require explicit evidence beyond existing ground-convoy coverage. This finite Foundry/x1 journey does not prove all-faction/speed balance, protected interception, field resupply, release load or complete1.0 acceptance. Preserve the reusable existing services and all retained worlds.
