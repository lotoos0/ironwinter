# M6 physical road market — local verification

This verifies the road-market slice, not all M6 or IRONWINTER1.0. Default new worlds remain civic-progression-1; market-1/catalog19 is an explicit preview. Rail, air logistics integration and protected interception remain required.

## Server evidence

- `tests/test_market_escrow.py`: integer rounding, conserved payment/refund, retained capacity-limited claims, stable finalization/replay and2000 seeded cases.
- `tests/test_market_persistence.py`: PostgreSQL reservations, world/party/catalog constraints, concurrent oversell/claims, rollback and receipt collisions.
- `tests/test_market_shipments.py`: actual paid carrier/route, receiver chronology barrier, physical arrival/return, partial capacity, recall, real starvation loss and fresh-worker replay after rollback.
- `tests/test_market_api.py`: operating Trading Post/capacities, public-book/private-contract filtering, strict authenticated CSRF/idempotent commands, two ordinary public accounts completing paid HTTP delivery, old-world inactivity and damaged-post recovery. Its isolated test-clock harness is not a player-accessible time control.
- Recorded exact backend verification:39 passed67.69s, Ruff/mypy119 passed, no Alembic drift. Main migration0021→0022 completed without resetting existing data; independent populated/empty-chain migration evidence is in PROGRESS.md.

## Browser evidence

Retained development world `08af2c25-9a22-4758-9f20-0cfb0814b338`, seller MarketFoundry and buyer MarketReceiver, two isolated Playwright CLI sessions. These browser users are audited operators because development worlds are admin-only; ordinary public-user authorization is separately covered above.

| Actual action | Observed result |
| --- | --- |
| Paid generator2/CC2/Trading Post and seller industry/training/army transfer | Operating facilities and one actual Supply Crawler; ordinary production funded the recruitment shortfall |
| Publish10steel at0.75credits using Polish decimal comma; buy6 |4500milli credits reserved,4000milli goods remain offered |
| Quote and dispatch real army, advance to receiver arrival |6000milli delivered,4500 seller claim collected; carrier physically returns |
| Buy2 more, cancel before dispatch, collect refund |1500milli refund collected, goods restored to offer |
| Close offer |4000milli unsold goods physically withdrawn; normal journey had zero resource grants |
| Separate audited receiver-storage fill leaving4 units room; dispatch10steel |4000milli delivered,3000 seller payment,4500 buyer refund; surviving6000milli cargo physically returned and ledgered |
| Final conservation | Market steel/credits sums zero; only actual convoy food/fuel consumption remains |
| PL390px and EN1440px | Real book/private contracts/actions translated; mobile width390 equals document width390; one main landmark |
| Abort lazy Market module | Translated error boundary; City navigation works; real Reload game recovers existing contracts |
| Abort fresh Market data request | Error/retry visible, no publish form; real retry recovers four retained contracts |
| Hold a successful real dispatch response11seconds | No quote requests after commit throughout delay and1second invalidation; exactly one persisted mission; later delivered1000milli food and collected1000milli credits |

Normal and boundary cases are distinct. The storage boundary explicitly grants18755whole steel after reading actual1241 buyer stock. A later polling regression explicitly grants10000coal to restore seller heat after its previous journey; neither grant is presented as normal progression. No troops, payment or XP were granted.

The polling regression is reproducible with `tools/browser/delay-market-dispatch.js` and its README. It forwards the actual command and delays only the response. The fix disables quote queries while any game command is busy, including success invalidation; it does not swallow legitimate quote errors. The pre-fix browser observed quote409 races on two otherwise successful dispatches; the fixed fresh session had only the initial anonymous-session401 before deliberate data-failure injection.

Latest source checks: `pnpm test` passed2 Node+8 Vitest; `pnpm --dir apps/web build` passed TypeScript/Vite847. Existing use-client/chunk-size warnings remain visible. Exact commands, IDs, timings, artifacts and automation corrections are recorded in PROGRESS.md. Screenshots are local ignored artifacts under `output/playwright/m6-market-*`.

## Remaining release scope

This finite development scenario is not full balance/load/security/season acceptance. Retained v16/v18 catalog hashes were checked unchanged. The road market must remain compatible as connected rail/air and legal protected interception are implemented; M7 diplomacy/protections must still enforce hostile participants at dispatch and arrival. Wider catalog balance, long-running seasons, all release E2E and operational drills remain M7–M10. No public deployment or default promotion is authorized by this record.
