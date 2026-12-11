# MarketFlow Platform

Enterprise direct-mail marketing data processing platform modelled on **LBG's MarketFlow**—delivering configurable data hygiene, simulated CASS/NCOA postal processing, deduplication, suppression, error-rate tolerance gates, DBM scoring, and end-to-end record lineage.

---

## Documentation
* [Project Brief](docs/build%20design.txt)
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
