# MarketFlow Playwright suite

This suite runs against a separate Docker Compose stack so its database, Redis queue, and file storage do not touch the regular local development stack. The backend and worker are real MarketFlow services; browser interactions are driven with page object models and backend cases call the running HTTP API.

## Run

From the repository root in PowerShell:

```powershell
./playwright/run-playwright.ps1
```

The script resets its isolated test database, starts services on ports 25173 (UI), 28000 (API), 25432 (Playwright PostgreSQL), and 26379 (Playwright Redis), seeds fictional partner data, installs Chromium if needed, runs all 281 cases, then removes the test stack and database volume while preserving cached frontend dependencies. Add `-KeepServices` to leave the completed stack available for inspection. Add `-Headed` to show the browser.

The 148 widget-registry cases exercise Python, SQL, and JSON validation plus publish and pipeline workflows. The 132 application-wide cases are split across dedicated Playwright files for authentication/access, partner configuration, campaigns, intake, pipeline/run monitoring, and each of the five user roles. The `end-to-end-testing.spec.ts` case onboards a partner, creates a campaign, publishes rulesets, submits and approves suppression lists, publishes a pipeline, runs a CSV through the Celery worker, and verifies the completed run in the browser. Browser navigation covers every tab available to Admin, Operations, Analyst, Read-only, and Campaign Creator. Backend cases call the running API, and browser cases use page objects.

Default local credentials in this isolated stack are `admin@marketflow.local` / `MarketFlow!2026` and `ops@marketflow.local` / `MarketFlow!2026`.

The generated HTML report is stored under `playwright/playwright-report`. Every browser-driven test attaches a screenshot and video recording; failure traces are also retained under `playwright/test-results`. API-only tests are reported with their request/assertion results and have no browser screen recording.
