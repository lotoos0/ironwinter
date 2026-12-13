# Local browser verification

## Catalog configuration recovery

Use the compiled web client with an isolated TestDB API. Mount a disposable
directory read-only in the API container and point its `CATALOG_PATH` at a
copy of catalog-v28.json inside that directory. Keep the repository source
files untouched. Sign in as a test administrator and open the Polish GM page.

1. Run `npx --package @playwright/cli playwright-cli -s=ironwinter run-code --filename=tools/browser/catalog-rejection.js`.
   Check that TestDB has no world with the returned name. The script checks
   the real 409 response, Polish and English messages and mobile form.
2. Replace the disposable copy with catalog-v29.json at the same path.
   Keep the page open. Run `npx --package @playwright/cli playwright-cli -s=ironwinter run-code --filename=tools/browser/catalog-recovery.js`.
3. Check that the returned ID identifies the only world with that name and
   exactly one world_created audit entry. The second submission is a new
   command after a confirmed rejection. Stop the disposable server.

## Transport failure checks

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

## Railway read recovery

On a disposable local runtime, sign in with an ordinary account that has joined a rail-enabled world, select English and enter its city. Run `rail-read-recovery.js` through the same CLI session's `run-code --filename`. It reloads, enters Railways, aborts actual track reads and requires the precise localized error used by `ErrorNotice`, then clicks its retry and requires a real successful response and disappearance of the alert. Inspect `document.documentElement.dataset.railReadRecovery`; require `status: passed`, at least one aborted request and an integer recovered row count. The helper removes its route even on failure. A syntax check alone does not establish browser acceptance.

The original temporary mobile helper matched the root `unavailable` translation instead of `errors.unavailable`, which is what `ErrorNotice` renders. Its timeout is recorded in PROGRESS.md; the corrected helper also uses an observed request failure and a fresh cache rather than depending on background polling.

## Railway cached revision refresh

Use an English ordinary account with a cached Railways screen and an active outgoing permission. Navigate to another game page, then run `rail-refresh-controls.js`. It holds real overview responses for three seconds, checks that the cached revoke control is disabled during the actual request, then requires it to become enabled after real reads finish. Require `document.documentElement.dataset.railRefreshControls === 'passed'`. It sends no mutation and does not replace server data. This regression caught an actual cached-revision conflict during the two-player browser journey. Do not wait for global networkidle in this polling application; observe the specific overview request. Pending delayed routes drain before cleanup.

## Railway module transport recovery

Use an English signed-in rail-enabled city and run `rail-lazy-recovery.js`. It matches the real Vite module or built Rail asset, aborts transport, requires the railway-specific fallback, verifies City navigation still works, then removes the fault and clicks Reload game. It requires a real rail overview after re-entering the railway screen. Inspect `document.documentElement.dataset.railLazyRecovery`; require `status: passed` and at least one aborted module. Both development and built localhost8080 variants were executed. It changes no balances, work or catalog data.

## Market module transport recovery

Use an English signed-in market-enabled city and run `market-lazy-recovery.js`. It aborts the actual Vite Market module or built asset, requires the market-specific fallback, verifies City navigation and recovers via the actual Reload game control and a real market overview. Require `document.documentElement.dataset.marketLazyRecovery` to contain `status: passed` and at least one aborted module. The Vite variant was executed during the two-player air journey; the compiled matcher is not new built-runtime evidence. It sends no mutation or mocked API body.

## Field-supply quote transport recovery

Use an English field-supply-enabled disposable test city with an active recipient and a real stationed courier. Open its Plan supply delivery form and select that courier. Keep the isolated test clock fixed during this check. Run `field-supply-quote-recovery.js`: it changes only the prospective food quantity to another valid milli amount, aborts the actual new quote read, requires the precise ErrorNotice and unavailable dispatch, then removes the fault and clicks Try again. It requires a real recovered meeting response; no stock, route or response body is substituted. Require `document.documentElement.dataset.fieldSupplyQuoteRecovery` to contain `status: passed` and at least one aborted read. The helper cleans up its route on failure. Its first run used an incorrect Retry label and timed out; the corrected actual Try again flow was executed successfully.


## Friendly supply recipient transport recovery

Use an English source-enabled disposable test city with a real permitted foreign recipient and valid open Field supply delivery quote. Keep its isolated clock fixed. Run friendly-supply-read-recovery.js; it aborts actual recipient polling, requires ErrorNotice and absent/disabled dispatch despite cached quote, removes the fault, clicks actual Try again and requires real authorized recipients and usable quote. Require document.documentElement.dataset.friendlySupplyReadRecovery to report status passed and at least one aborted read. It sends no mutation or mocked body and cleans up its route on failure. Executed successfully on the explicit source/army boundary browser world; this does not prove a normal paid foreign progression path.

## City attack cached quote recovery

On a disposable local city-combat-1 test world, sign in as an ordinary player, select English and open Diplomacy. Select a currently visible legal target and an actual stationed nonempty field army; wait for its real quote. Keep the isolated clock fixed. Run `city-attack-quote-recovery.js` with the same Playwright CLI session's `run-code --filename`. It aborts actual quote polling after data is cached, requires the localized transport error and disabled dispatch, removes the fault, clicks Try again and requires a real successful quote with target/pair/world revisions and usable dispatch. It sends no mutation or substitute API body. Require `document.documentElement.dataset.cityAttackQuoteRecovery` to contain `status: passed` and at least one aborted read. Route cleanup runs even on failure. Executed successfully on the explicit source/strength fixture; this is not evidence of normal paid army acquisition.
