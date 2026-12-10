# MarketFlow Platform — Architecture Reference

**Version:** 1.0  
**Aligned With:** [build design.txt](build%20design.txt) & [agile-breakdown.md](agile-breakdown.md)
**Purpose:** Single source of truth for developers building the MarketFlow platform locally (Docker Compose) and deploying to AWS (ECS Fargate + S3/CloudFront + Terraform).

---

## 1. Architectural Principles & Non-Negotiable Rules

1. **Config-Driven Rules (Non-Negotiable):** Business rules, validation bounds, match keys, suppression rules, and error-rate tolerances (`warn` / `stop`) live in PostgreSQL configuration—**never hard-coded in Python**.
2. **Reproducibility & Replayability:** Every pipeline `Run` pins an immutable `ruleset_version_id` and `reference_version_ids`. Re-running the same raw file with the same versions produces identical output.
3. **Asynchronous & Resumable:** Uploads return immediately (`202 Accepted`) with a `run_id`. Heavy processing runs in Celery workers with step checkpoints stored in S3/Parquet + PostgreSQL so a crashed worker resumes from the failed step.
4. **1M-Record Scale (< 30 Minutes):** Pipeline stations use **Polars** (vectorized, multi-threaded DataFrames + Parquet staging) rather than row-by-row Python loops, combined with PostgreSQL bulk `COPY`/batch inserts.
5. **Security & Zero-PII Logs:** RBAC (`Admin`, `Data Operations`, `Analyst`, `Read-only`), partner-level data isolation, Maker-Checker approvals, PII masking by role, encryption at rest/in transit, and **zero PII in application logs**.

---

## 2. High-Level System & AWS ECS Fargate Architecture

```text
+-----------------------------------------------------------------------------+
|                    USER BROWSER (4 Isolated Role URLs)                      |
|   /login/admin -> /admin   |   /login/operations -> /operations             |
|   /login/analyst -> /analyst |   /login/readonly -> /readonly               |
+--------------------------------------+--------------------------------------+
                                       | HTTPS
                                       v
+-----------------------------------------------------------------------------+
|                 Amazon CloudFront + S3 (React SPA Hosting)                  |
+--------------------------------------+--------------------------------------+
                                       | /api/* & /health
                                       v
+----------------------- AWS ECS Fargate Cluster -----------------------------+
|                                                                             |
|  +----------------------------------+    +-------------------------------+  |
|  | FastAPI Backend (ECS Service)    |    | Celery + Polars Worker (ECS)  |  |
|  | - JWT Auth & 4-Role RBAC         |    | - 9-Station Pipeline Engine   |  |
|  | - Multi-Partner Isolation        |    | - Parquet Step Checkpoints    |  |
|  | - Maker-Checker & OpenAPI /docs  |    | - Bulk COPY Lineage Writer    |  |
|  +--------+--------------+----------+    +--------+-------------+--------+  |
|           |              |                        |             |           |
+-----------|--------------|------------------------|-------------|-----------+
            |              |                        |             |
            | Enqueue      v                        |             |
            |     +------------------+              |             |
            |     | ElastiCache Redis|--------------+             |
            |     | (Job Queue)      |                            |
            |     +------------------+                            |
            v                                                     v
+------------------------+     +------------------------+     +---------------+
| Amazon RDS PostgreSQL  |     | Amazon S3 (AES-256)    |     | AWS Secrets   |
| - Users & PartnerAccess|     | - Raw Partner Files    |     | Manager &     |
| - Rulesets & Tolerances|     | - Parquet Checkpoints  |     | CloudWatch    |
| - Run Metrics & Lineage|     | - CASS / NCOA / Supp   |     | (Zero-PII     |
| - Immutable Audit Logs |     | - Mail & Rejects CSVs  |     |  JSON Logs)   |
+------------------------+     +------------------------+     +---------------+
```

### Local Development Parity (Docker Compose)
* **Frontend:** React (Vite dev server)
* **Backend:** FastAPI (`uvicorn`)
* **Worker:** Celery worker (same Python codebase as ECS Fargate)
* **Queue:** Redis container
* **Database:** PostgreSQL 16 container
* **Object Storage:** Local `./storage` volume or MinIO (S3-compatible) abstracted behind a `StorageClient` interface so local and AWS S3 behave identically.

Run the complete local stack with `docker compose up --build`. Compose starts PostgreSQL and Redis first, then the API, Celery worker, Celery scheduler, and React development server. The API healthcheck validates PostgreSQL and Redis through `/health`; Swagger/OpenAPI is available at `/docs`.

The scheduler runs landing discovery and slow/stalled-run monitoring every minute and runs retention purge once per day. `RETENTION_DAYS` and `SLOW_RUN_THRESHOLD_MINUTES` are environment configuration, not code constants. See [runbook.md](runbook.md) for incident recovery and purge procedures.

---

## 3. Pipeline Engine: 9-Station Factory Line & Tolerance Gate

Each run executes sequentially through discrete, checkpointed stations. Between stations, intermediate datasets are persisted as **Parquet** files in S3/storage (`s3://<bucket>/runs/<run_id>/step_<n>.parquet`).

```text
[1. Intake & Layout Map] ---> [2. Validation] ---> [3. Hygiene + CASS + NCOA]
  - CSV / XLSX check           - Required fields    - Standardise names/addr
  - SHA-256 raw archive        - ZIP, State, DOB    - CASS ZIP+4 & DPV flag
  - Map to standard Parquet    - Junk -> ReasonCode - NCOA movers (keep old)
                                      |                      |
                                      v                      v
                            +---------------------------------------+
                            |   6. Error-Rate Tolerance Gate        |
                            |   (Config-driven Warn / Stop limits)  |
                            +---------+-------------------+---------+
                                      |                   |
                             OK / WARN|              STOP |
                                      v                   v
[4. Deduplication] <--- (continues) --+         [Pause: NEEDS_REVIEW]
  - Match key (intra & cross)                     - Data Ops investigates
  - Keep survivor, log dupes                      - Admin Approves -> Resume
        |                                         - Or Rejects -> REJECTED
        v
[5. Suppression] ---> [Tolerance Gate] ---> [7. Selection & DBM Scoring]
  - Do-Not-Mail, Deceased                     - Propensity score & deciles
  - Existing Cust, Prior Resp                 - Control group holdout
  - State/Product & Freq rules                - Mail cap & key_code
                                                        |
                                                        v
                                            [8. Output & Reporting]
                                              - Final Mail CSV
                                              - Rejects CSV w/ reasons
                                              - Reconciled Waterfall
```

### Station Responsibilities
| Station | Input | Output / Side Effects | Reason Codes / Flags |
| :--- | :--- | :--- | :--- |
| **1. Intake** | Raw CSV / Excel | Raw file archived untouched (SHA-256); columns mapped via partner layout; `raw_in_count` logged | `REJECTED_INTAKE` (empty, corrupt, missing mandatory columns) |
| **2. Validation** | Mapped Parquet | Required fields (`first_name`, `last_name`, `address_1`, `city`, `state`, `zip`), ZIP/state/DOB/age range, junk list | `VAL_MISSING_FIELD`, `VAL_INVALID_ZIP`, `VAL_INVALID_STATE`, `VAL_AGE_OUT_OF_RANGE`, `VAL_JUNK_VALUE` |
| **3. Hygiene & Postal Sim** | Validated Parquet | Case/space/abbreviation normalisation, split combined fields; **CASS sim** (`ZIP+4`, `DPV`: `CONFIRMED`, `MISSING_UNIT`, `NOT_DELIVERABLE`); **NCOA sim** (new address applied, old address kept in lineage) | `CASS_UNDELIVERABLE`, `CASS_MISSING_UNIT`, `NCOA_MOVED` (changed, not rejected) |
| **4. Deduplication** | Postal-clean Parquet | Deterministic `match_key`; intra-file + cross-file (same campaign) grouping; survivorship (most recent `received_date`, then completeness) | `DEDUP_DUPLICATE` (linked to `survivor_record_id`) |
| **5. Suppression** | Deduplicated Parquet | Match against active lists (`DO_NOT_MAIL`, `DECEASED`, `EXISTING_CUSTOMER`, `PRIOR_RESPONDER`), state/product exclusions, contact-frequency cooldown | `SUPP_DO_NOT_MAIL`, `SUPP_DECEASED`, `SUPP_EXISTING_CUST`, `SUPP_PRIOR_RESP`, `SUPP_STATE_EXCLUDED`, `SUPP_CONTACT_FREQ` |
| **6. Tolerance Gate** | Step counts | Evaluates `rejected / in` (or configured metric) against partner/global `warn_pct` and `stop_pct` | `OK`, `WARN`, `STOP` → pauses run as `NEEDS_REVIEW` |
| **7. Selection & Scoring** | Clean mailable Parquet | Segmentation filters, propensity score, deciles `1–10`, optional `CONTROL_GROUP`, `max_mail_quantity` cap, `key_code` (`campaign_partner_decile`) | `CONTROL_GROUP`, `SEL_OVER_CAP` |
| **8. Output & Reporting** | Selected + Rejects | Final Mail File CSV, Rejects CSV (masked by role if needed), Waterfall reconciliation (`raw_in = final_mail + sum(rejects)`) | N/A |

---

## 4. PostgreSQL Data Model (SQLAlchemy)

### Core Configuration & Security Tables
* `users`: `id`, `email`, `full_name`, `password_hash`, `role` (`ADMIN`, `DATA_OPS`, `ANALYST`, `READ_ONLY`), `partner_id` (primary), `is_active`, `created_at`
* `user_partner_access`: `id`, `user_id`, `partner_id`, `created_at` (supports assigning one or more partners to any user for multi-partner isolation)
* `partners`: `id`, `code`, `name`, `contacts_json`, `delivery_schedule_cron`, `is_active`
* `partner_layouts`: `id`, `partner_id`, `version`, `column_map_json` (source → standard field), `file_format` (`CSV`, `XLSX`, `FIXED`), `is_active`
* `campaigns`: `id`, `partner_id`, `name`, `product_code`, `max_mail_quantity`, `control_group_pct`, `drop_date`
* `ruleset_versions`: `id`, `version_number`, `effective_from`, `effective_to`, `validation_rules_json`, `hygiene_rules_json`, `match_key_config_json`, `scoring_config_json`, `created_by`, `approved_by`
* `tolerance_rules`: `id`, `ruleset_version_id`, `partner_id` (nullable = global default), `step_name`, `metric_name`, `warn_threshold_pct`, `stop_threshold_pct`
* `suppression_rules`: `id`, `ruleset_version_id`, `product_code`, `excluded_states_json`, `contact_frequency_days`
* `reference_versions`: `id`, `ref_type` (`CASS`, `NCOA`, `SUPP_DO_NOT_MAIL`, `SUPP_DECEASED`, `SUPP_EXISTING`, `SUPP_RESPONDER`), `version_number`, `storage_uri`, `checksum_sha256`, `record_count`, `effective_from`

### Execution, Lineage & Audit Tables
* `runs`: `id`, `partner_id`, `campaign_id`, `ruleset_version_id`, `status` (`QUEUED`, `RUNNING`, `NEEDS_REVIEW`, `COMPLETED`, `REJECTED_INTAKE`, `REJECTED_BY_USER`, `FAILED`), `current_step`, `raw_file_uri`, `raw_checksum_sha256`, `mail_file_uri`, `rejects_file_uri`, `started_at`, `completed_at`, `triggered_by`
* `run_step_metrics`: `id`, `run_id`, `step_name`, `in_count`, `passed_count`, `changed_count`, `rejected_count`, `tolerance_status` (`OK`, `WARN`, `STOP`), `checkpoint_uri`, `duration_ms`
* `records`: `id` (`UUID`), `run_id`, `partner_id`, `raw_row_num`, `status` (`PASSED`, `REJECTED`, `MAILED`, `CONTROL_GROUP`, `OVER_CAP`), `final_step`, `reason_code`, `survivor_record_id`, `match_key`, `propensity_score`, `decile`, `key_code`, PII fields (stored encrypted at rest via RDS/KMS; masked in API responses for non-privileged roles)
* `record_lineage`: `id`, `record_id`, `run_id`, `step_name`, `status`, `reason_code`, `before_snapshot_json`, `after_snapshot_json`, `created_at`
* `approval_requests` (Maker-Checker): `id`, `entity_type` (`TOLERANCE_RULE`, `RULESET`, `SUPPRESSION_LIST`, `RUN_OVERRIDE`), `entity_id`, `payload_json`, `status` (`PENDING`, `APPROVED`, `REJECTED`), `maker_id`, `checker_id`, `comment`, `created_at`, `decided_at`
* `audit_logs` (Append-Only / Immutable): `id`, `timestamp`, `user_id`, `action`, `entity_type`, `entity_id`, `old_value_json`, `new_value_json`, `checker_id`

> [!TIP]
> **Performance Note for 1M+ Records:** Writing 1M × 7 = 7M `record_lineage` rows via ORM one-by-one will blow past 30 minutes. Instead, each Polars station writes its step diff/lineage to Parquet and bulk-loads `records` / `record_lineage` using PostgreSQL `COPY` (via `psycopg`) in batches of 100k rows.

---

## 5. Security, RBAC & Data Protection Architecture

| Capability | `Admin` | `Data Operations` | `Analyst` | `Read-only` |
| :--- | :---: | :---: | :---: | :---: |
| Manage Users, Roles, Permissions & Partner Access | Yes | No | No | No |
| Onboard Partners, Layouts, Schedules & Reference Data | Yes | Use existing / Submit new layout (Maker) | No | No |
| Configure Business Rules & Tolerances | Yes | No | No | No |
| Upload Partner Files, Start/Monitor/Retry Runs | Yes | Yes | No | No |
| Submit Suppression List Uploads (Maker) | Yes | Yes | No | No |
| Review Validation Failures & Investigate Breaches | Yes | Yes | View Stats | No |
| Approve Sensitive Changes / Maker-Checker (`checker != maker`) | Yes (Checker) | No | No | No |
| Download Authorised Output Files (Mail / Rejects) | Yes | Yes | Authorised Reports | No |
| View Dashboards, Quality/Trends, Dedupe/Suppression Stats | Yes | Yes | Yes | Authorised Only |
| Configure Campaign Selection Criteria & Scoring Analysis | Yes | No | Yes | No |
| View Unmasked PII / Audit Info | Yes | Yes | Masked/Authorised | **Masked Only** |

* **Partner Isolation:** FastAPI dependency injects `current_user.partner_id`; all queries filter `WHERE partner_id = :partner_id` unless user has global scope (`Admin` / `Data Operations`).
* **Maker-Checker Enforcement:** `Data Operations` submits new layout configurations and suppression list uploads for approval; `Admin` reviews and approves sensitive changes requested by other users. API rejects `checker_id == maker_id` with `403 Forbidden`.
* **PII-Free Logging:** Custom `structlog` processor strips/redacts keys (`first_name`, `last_name`, `address_1`, `dob`, `ssn`, `zip`) before writing JSON logs to stdout/CloudWatch.

---

## 6. FastAPI Endpoint Map (OpenAPI `/docs`)

* **Auth & Admin Users:** `POST /api/v1/auth/login` (with `expected_role`), `POST /api/v1/auth/register`, `GET /api/v1/auth/me`, `GET/POST /api/v1/users`, `PUT /api/v1/users/{id}`, `PATCH /api/v1/users/{id}/status`, `PUT /api/v1/users/{id}/partners`
* **Partners & Layouts:** `GET/POST /api/v1/partners`, `GET/PUT /api/v1/partners/{id}/layout`, `GET/PUT /api/v1/partners/{id}/tolerances`
* **Runs & Intake:** `POST /api/v1/runs/upload`, `GET /api/v1/runs`, `GET /api/v1/runs/{run_id}`, `POST /api/v1/runs/{run_id}/retry`, `GET /api/v1/runs/{run_id}/download/mail`, `GET /api/v1/runs/{run_id}/download/rejects`
* **Run Review & Maker-Checker:** `POST /api/v1/runs/{run_id}/decision` (`APPROVE` / `REJECT` + comment), `GET /api/v1/approvals`, `POST /api/v1/approvals/{id}/decide`
* **Rules & Reference Data:** `GET/POST /api/v1/rulesets`, `POST /api/v1/reference-data/{ref_type}/upload`, `GET /api/v1/reference-data`
* **Sandbox:** `POST /api/v1/sandbox/simulate` (non-destructive what-if against historical `run_id`)
* **Lineage, Analytics & Audit:** `GET /api/v1/lineage`, `GET /api/v1/analytics/partner-trends`, `GET /api/v1/audit-logs`
* **Operations:** `POST /api/v1/operations/retention/purge?dry_run=true|false`
* **Health:** `GET /health` (checks DB + Redis connectivity)

---

## 7. Repository Structure

```text
MarketFlow/
├── backend/
│   ├── app/
│   │   ├── api/v1/            # FastAPI routers (auth, partners, runs, rules, lineage, sandbox)
│   │   ├── core/              # Config (env vars), security (JWT/RBAC/masking), logging (PII-free)
│   │   ├── db/                # SQLAlchemy models, Alembic migrations, bulk COPY helpers
│   │   ├── pipeline/          # Polars 9-station engine (intake, validate, hygiene, cass, ncoa, dedupe, suppress, tolerance, select)
│   │   ├── services/          # StorageClient (Local/S3), Maker-Checker, Sandbox, Audit
│   │   └── worker/            # Celery app & resumable task definitions
│   ├── tests/
│   │   ├── unit/              # pytest unit tests (≥80% coverage on pipeline & rules)
│   │   ├── integration/       # Real PostgreSQL integration tests
│   │   └── e2e/               # Playwright for Python E2E tests
│   ├── Dockerfile             # Shared image for FastAPI & Celery Worker
│   └── pyproject.toml
├── frontend/
│   ├── src/
│   │   ├── pages/             # Dashboard, Upload, RunReport (Waterfall), Lineage, Partners, Rules/Sandbox, Approvals
│   │   ├── components/
│   │   └── api/               # Typed API client
│   ├── Dockerfile
│   └── package.json
├── infra/terraform/
│   ├── modules/               # vpc, rds, redis, s3, ecr, ecs_fargate, cloudfront, secrets
│   └── environments/          # dev/, qa/, prod/
├── scripts/
│   └── generate_synthetic_data.py   # Faker 1M+ records across 5+ partners + defect manifest
├── .github/workflows/         # PR lint/test + ECR build + ECS Fargate & S3/CloudFront deploy
├── docker-compose.yml
├── docs/
│   ├── agile-breakdown.md
│   ├── architecture.md
│   ├── build design.txt
│   └── runbook.md
└── README.md
```

---

## 8. Environment & Deployment Strategy (`dev` / `qa` / `prod`)

* **Terraform (`infra/terraform/`):** Provisions isolated `dev`, `qa`, and `prod` stacks (VPC, private-subnet RDS PostgreSQL + ElastiCache Redis, S3 buckets, ECR, ECS Fargate Cluster + FastAPI/Celery Services, S3 + CloudFront for React, Secrets Manager, CloudWatch).
* **GitHub Actions (`.github/workflows/`):**
  1. **On Pull Request:** Lint (`ruff`), run `pytest` (≥80% pipeline/rules coverage) + integration tests, build Docker images.
  2. **On Merge to `main`:** Push Docker images to ECR → update `qa` ECS Fargate services → build React & sync to `qa` S3 + CloudFront invalidation.
  3. **Production Release:** Manual approval gate in GitHub Environments → deploy same immutable ECR image + React build to `prod`.
