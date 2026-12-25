# Infrastructure backlog

Recorded by the owner on **2026-12-25** after the MERGE-01A audit. None of these items is implemented or authorized. Each one needs separate owner approval before work begins.

| ID | Item | Why | Source |
| --- | --- | --- | --- |
| INF-01 | Validate the web Docker build in CI | CI runs `pnpm build` in a full checkout and never builds `apps/web/Dockerfile`, so it stayed green while the image could not be built. | MERGE-01A, blocker B1 |
| INF-02 | Art guard tests that do not depend on the private artwork pack, using synthetic test files | Without the pack, 5 of the 6 tests in `tools/art-guard.test.mjs` are skipped, so CI runs only one of them. | MERGE-01A |
| INF-03 | Check the unresolved CSS references in the build without artwork | The CSS built without the pack keeps 27 `url()` references to files that are not in `dist`. The visual effect has not been checked. | MERGE-01A |
| INF-04 | Consider protecting the `main` branch | `main` has no branch protection or rules. | MERGE-01A |
