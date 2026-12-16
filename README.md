# MarketFlow Platform

Enterprise direct-mail marketing data processing platform delivering configurable data hygiene, simulated CASS/NCOA postal processing, deduplication, suppression, error-rate tolerance gates, DBM scoring, and end-to-end record lineage.

---

## Documentation
* [Presentation-friendly Architecture Overview](docs/architecture-presentation.md)
* [Architecture Reference](docs/architecture.md)
* [Agile Breakdown (Epics & Stories)](docs/agile-breakdown.md)
* [Operations Runbook](docs/runbook.md)
* [AI Prompt and Decision Log](docs/ai-prompt-log.md)

---

## Quick Start (Local Docker)

### Prerequisites
* Docker Desktop (with Docker Compose v2)
* Git

### 1. Configure Environment
```powershell
Copy-Item .env.example .env
```

The committed `.env.example` supplies safe local defaults. A local `.env` is optional and overrides those defaults when Compose starts. Never use these development secrets in QA or production; inject secrets through the deployment environment.

### 2. Start All Services
```powershell
docker compose up --build
```

To run in the background:

```powershell
docker compose up --build -d
docker compose ps
```

### 3. Access Services
* **Frontend (React):** http://localhost:5173
* **Backend API (FastAPI):** http://localhost:8000
* **OpenAPI / Swagger Docs:** http://localhost:8000/docs
* **Health Check:** http://localhost:8000/health

The Compose stack contains six services: PostgreSQL, Redis, FastAPI, a Celery worker, the Celery scheduler, and the React development server. The API accepts uploads and queues work; the worker executes the pipeline; the scheduler scans landing folders, monitors slow runs, and runs the daily retention job.

In local development, FastAPI reloads source changes automatically, but the Celery worker and scheduler do not. After changing backend pipeline or intake code, wait for active jobs to finish and run `docker compose restart worker scheduler` before uploading another file. This ensures the API and background processes use the same code.

Verify the API after startup:

```powershell
curl.exe http://localhost:8000/health
curl.exe http://localhost:8000/docs
```

### 4. Run Backend Tests
```powershell
docker compose exec backend pytest
```

Pytest creates a disposable PostgreSQL database and temporary storage for each
suite run. Test uploads and published test rules never alter the running local
development data. Run the suite after the Docker stack is healthy.

Useful commands:

```powershell
docker compose logs --since 15m backend worker scheduler
docker compose exec backend ruff check app tests
docker compose exec frontend npm run build
docker compose down
```

## Local development flow

1. Sign in through one of the role portals. Development users are created automatically with password `MarketFlow!2026`; change these credentials before any shared deployment.
2. Create partners, campaigns, layouts, rulesets, and reference-data versions through the UI. Domain data is not recreated on container restart.
3. Upload a CSV/XLSX file from the Data Operations portal. The API returns a `run_id` immediately and the Celery worker processes the run asynchronously.
4. Monitor the waterfall, tolerance gates, notifications, lineage, and output files from the appropriate role portal.

The local PostgreSQL and storage volumes persist across restarts. To intentionally remove local development data, stop the stack and remove only the project volumes with `docker compose down -v`; this is destructive and must not be used against a shared environment.

## Configuration and security

Rules, tolerances, layouts, reference-data versions, and retention thresholds are configuration-driven. Set `PII_ENCRYPTION_KEY`, `JWT_SECRET_KEY`, `RETENTION_DAYS`, `SLOW_RUN_THRESHOLD_MINUTES`, and `NOTIFICATION_WEBHOOK_URL` through environment-specific secrets/configuration. Logs are JSON and redact PII recursively. Raw files and database PII are encrypted at rest and are removed by the configured retention process.

See [docs/runbook.md](docs/runbook.md) for health checks, failed-run recovery, alerts, and retention purge procedures.

## Local release with dummy files

For a clean installation on the same Windows computer, run `./scripts/start-local-pilot.ps1` from the repository root. Open http://localhost:5180 and register the first Admin through the Admin portal. This installation has its own database, queue and file storage. The data in your development workspace at port 5173 stays there.

The script generates `pilot.env.local` on first launch. Keep it with the database and file-volume backups: it contains the database and encryption secrets needed to reopen the installation. Reuse the script to update the images. Stop the release with `docker compose --env-file pilot.env.local -f compose.pilot.yml stop`.

In Admin, use **Configure** to create partners, campaigns, layouts, rules and reference data. Use **Review** for approval requests and sandbox testing. In **Pipelines**, choose a partner, select published configuration, validate and publish. Upload a dummy file and open **Runs & downloads** and **Record lineage** to check the results.

### Configure a mailing run

1. In Admin, open **Configure** and select your partner. Approve the incoming prospect layout and publish the business rules, client instructions and reference files you want to use.
   In **File layouts** (Widget 1), configure the header mappings. File acceptance checks are inherited from the selected layout or use the defaults for new layouts. Publish the layout, then select the current layout or pin its version in **Pipeline Designer**. For example, `NWL_PROSPECTS_YYYYMMDD.csv` accepts `NWL_PROSPECTS_20261212.csv`. Existing layouts acquire the new checks when an admin publishes a configured version.
2. For a combined audience, upload a CSV under **Member populations**. The required headers appear above the upload field. Supply a row for each member and product holding, review the row count and publish the file. Use **Campaign media links** and **Test addresses** to publish the corresponding CSVs.
3. In **Pipeline Designer**, choose the same partner. Add **Universe assembly** and **Member match**, then choose the published member file and the campaign eligibility rule. Add **Media link**, **Test-address insertion**, **Post-hygiene audit** and **Spoken key** as needed. The test-copy setting determines whether team addresses use part of the campaign quantity or add to it.
4. Validate the pipeline, save a draft or publish it for new runs. Upload the fictional prospect file, then open **Runs & downloads** for counts, output files and rejection reasons. The **Record lineage** screen shows stage decisions.

A published partner pipeline applies to that partner's campaigns. Choose the member population accordingly. A media table needs a row for each campaign that will use it. Letter-shop delivery requires confirmed destination and quality specifications. The local workflow ends with downloadable files.
