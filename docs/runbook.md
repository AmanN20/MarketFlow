# MarketFlow Operations Runbook

This runbook covers the local Docker stack and the production operating model. All operational logs and alerts must contain identifiers and metrics only; never paste customer names, addresses, dates of birth, source rows, or file contents into tickets or chat.

## Health checks

1. Check `GET /health`. A `healthy` response means PostgreSQL and Redis responded successfully; `degraded` identifies the failing dependency in the JSON response.
2. Check the API, worker, and scheduler containers:

   ```powershell
   docker compose ps
   docker compose logs --since 15m backend worker scheduler
   ```

3. Search logs by `run_id`, `partner_id`, `current_step`, or `event`. Do not search or print PII fields.
4. In deployed environments, route JSON stdout to the platform log service and alert on `pipeline_run_failed`, `pipeline_run_slow_or_stalled`, `health_check_completed` with `status=degraded`, and notification delivery failures.

## Failed or stalled runs

1. Open Run Monitoring and inspect the run status, current step, step metrics, and notification history.
2. For `FAILED`, correct the infrastructure or configuration cause and use Retry. Retry resumes from the last persisted checkpoint.
3. For `NEEDS_REVIEW`, follow the Maker-Checker approval process. Include only the run ID, step, counts, and reason code in the decision comment.
4. A `RUN_SLOW` alert means a `RUNNING` run exceeded `SLOW_RUN_THRESHOLD_MINUTES`. A `RUN_STALLED` alert means a queued run exceeded the same threshold. Check worker and Redis health before retrying.
5. Never manually edit a run, lineage, audit log, or output file in PostgreSQL or storage.

## Retention purge

Retention is environment-configured through `RETENTION_DAYS` (default: 90 days). Only terminal runs older than the configured period are eligible.

Preview the purge as an Admin:

```powershell
curl -X POST "http://localhost:8000/api/v1/operations/retention/purge?dry_run=true" -H "Authorization: Bearer <admin-token>"
```

Execute it only after reviewing the candidate counts:

```powershell
curl -X POST "http://localhost:8000/api/v1/operations/retention/purge?dry_run=false" -H "Authorization: Bearer <admin-token>"
```

The scheduled Celery task runs once per day. Purging removes raw/input/output objects, record-level PII, and lineage snapshots. It retains non-PII run metadata and appends a `DATA_RETENTION_PURGED` audit record. Audit logs themselves are immutable and are not purged by this operation.

If an object store is temporarily unavailable, the purge logs the object-delete failure and still removes database PII. Resolve the storage issue and verify the audit summary; do not restore customer data from logs.

## Partner PDF reports

Admin and Data Operations can select a finished run in run monitoring, download its PDF, and confirm **Email report**. The only destination is the active run partner's saved contact email. No email is sent automatically. Completed, failed and rejected runs receive encrypted summaries under the run storage prefix. Existing retained runs generate a missing PDF on demand. A run waiting for review is still in progress.

For local Compose, create `sendgrid.env.local` in the repository root (ignored by Git). Set the two variables below privately. Use a SendGrid key with Mail Send permission and a verified sender address. Only the API container needs them.

```dotenv
SENDGRID_API_KEY=
SENDGRID_SENDER_EMAIL=
```

After changing those settings, recreate the local pilot API and web proxy with `docker compose --env-file pilot.env.local -f compose.pilot.yml up -d --force-recreate --no-deps backend web`. For ECS, configure the same variables through Secrets Manager references on the API task definition before enabling email. Local credentials do not propagate to AWS.

An ACCEPTED audit entry means SendGrid accepted the request, not that the inbox received it. Check SendGrid activity before resending after an UNKNOWN result. REJECTED indicates a non-202 response. No contact address or PDF content is included in these audit entries.

## Notification delivery

In-app notifications are persisted for authorized users. If `NOTIFICATION_WEBHOOK_URL` is configured, the same PII-free event payload is sent to that endpoint. Webhook delivery failure does not fail a pipeline run; inspect notification history for `FAILED` delivery status.

## Deployment and recovery

1. Run the backend tests and frontend production build before deployment.
2. Deploy the API, worker, and scheduler from the same image revision.
3. Verify `/health`, one worker task, and scheduler registration after rollout.
4. If a deployment is unhealthy, roll back the image revision, preserve the database, and retry failed runs only after the worker is healthy.

### AWS ECS Fargate pilot

The deployed pilot follows `docs/architecture.md`: CloudFront/S3 serves the UI, and ECS runs the API, worker, and scheduler against private RDS PostgreSQL and Redis. Use the exact AWS checks and rollback notes in [aws-pilot-deployment.md](aws-pilot-deployment.md). CloudWatch log groups are `/ecs/marketflow-pilot/api`, `/ecs/marketflow-pilot/worker`, and `/ecs/marketflow-pilot/scheduler`.

The Fargate RDS database was initialized fresh. The EC2 Compose database is retained and has not been migrated. Keep the EC2 pilot until its required configuration and run data are exported or deliberately recreated in Fargate.
