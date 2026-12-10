# MarketFlow AI Prompt and Decision Log

This file records the implementation guidance and architectural decisions used while building MarketFlow. It is intentionally free of customer data, credentials, and personal information.

## Authoritative specification

- `docs/build design.txt` is the product and architecture source of truth.
- Jira tickets are implementation slices. A ticket cannot be considered complete if its functionality is not connected to the actual API, database, pipeline, UI, permissions, and tests required by the design.
- Historical rules, layouts, tolerances, reference-data versions, audit records, and pipeline lineage are immutable or append-only where required by the design.

## Major implementation prompts and decisions

1. **Admin platform:** Build role-based administration for users, partners, layouts, rules, reference data, audit history, and approvals. Reuse approved layouts and keep rules/tolerances configuration-driven.
2. **Pipeline:** Process partner CSV/XLSX files through intake, validation, hygiene, simulated CASS/DPV, simulated NCOA, match-key generation, deduplication, suppression, tolerance gates, selection, and output generation. Persist step metrics and record-level lineage.
3. **Historical reproducibility:** Pin ruleset, layout, tolerance, and reference-data versions to each run. Sandbox and replay operations must never mutate production runs or results.
4. **Security:** Enforce role and partner scope on every data query. Encrypt PII at rest, mask it for roles without raw-PII access, keep logs PII-free, and prevent audit-log updates/deletes through application APIs.
5. **Operations:** Use Celery and Redis for asynchronous/resumable processing. Emit structured JSON events, notify authorized users about run outcomes and slow/stalled runs, and purge expired raw files and run-level PII according to environment configuration with an audit entry.
6. **Local parity:** Use Docker Compose for PostgreSQL, Redis, FastAPI, Celery worker, Celery scheduler, and React. The local stack must expose `/health` and `/docs`, and the same worker code must be deployable to the target AWS architecture.

## Verification standard

Before a ticket is handed off, run the relevant backend tests, the complete backend suite, the frontend production build, lint/compile checks, and `git diff --check`. Known failures must be reported rather than hidden or attributed to unrelated work.
