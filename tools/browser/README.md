# Local browser verification

Use a disposable local development server and account. These scripts inject transport failure without mocking balances, jobs or API responses. They are Playwright CLI functions, not application runtime code.

1. Open/sign in with Playwright CLI and enter a development city. Capture a fresh snapshot and select an affordable construction/upgrade.
2. Run `npx --package @playwright/cli playwright-cli -s=ironwinter run-code --filename=tools/browser/drop-construction-response.js`.
3. Click the observed construction button. The real API commits once; its response and the first automatic retry are deliberately dropped. Expect the uncertainty notice and original-command retry button. Other commands must be blocked in this tab.
4. Reload; the uncertainty notice must survive. Capture a fresh snapshot.
5. Run the corresponding `restore-construction-transport.js`, then click the observed original-command retry button. The persisted receipt must confirm the result without another cost/job.
6. Inspect the resource ledger and actual PostgreSQL job/outbox rows. Assert one job, one reservation and one completion. Reload and check console/network; only deliberately injected errors should have occurred.

M1 also verified two independent CLI sessions (`ironwinter`, `ironwinter-player2`), PL/EN/mobile, GM role/isolation, cancellation/refunds, and a real API/worker stop/start while construction became overdue. Exact results are in docs/PROGRESS.md. The full release E2E/CI suite remains a later release gate.

## Market dispatch polling regression

Use a joined development world with an operating Trading Post, an actual accepted order and a paid stationed transport army. In Market, prepare that order and select the army; wait for its real quote. This test sends the convoy and consumes its real supplies.

1. Run `delay-market-dispatch.js` through the same CLI session's `run-code --filename`.
2. Click the observed dispatch button and accept the native confirmation exactly once.
3. Wait for `document.documentElement.dataset.marketDispatchRegression` using `page.waitForFunction` in CLI `run-code`, then parse its JSON. Require `status: passed` and `quotesAfterCommit: 0`; fail on a missing result or any other status. Confirm the contract displays in transit and only one mission was persisted.
4. The helper forwards the actual request to the server and holds only its real response for11seconds, exceeding the10second quote interval. It also observes the first second of success invalidation. It never substitutes balances, prices, mission identities or response bodies. The old enabled quote reproduces the failure while the command is still pending; the fixed screen disables it throughout command execution/invalidation.
5. Complete or recall the actual convoy through normal game rules. Record evidence and any expected injected latency separately from normal journeys. The one-use route/listener removes itself; reload afterward if the session was interrupted.
