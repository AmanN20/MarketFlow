"""Operational monitoring and retention jobs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import logger
from app.db.models import ProspectRecord, RecordLineage, Run
from app.services.audit import log_audit
from app.services.notifications import notify_run_event
from app.services.storage import storage_client

_TERMINAL_RUN_STATES = {"COMPLETED", "FAILED", "REJECTED_INTAKE", "REJECTED_BY_USER"}


def monitor_runs(db: Session, *, now: datetime | None = None) -> dict:
    """Create one idempotent alert for each slow or stalled active run."""
    now = now or datetime.now(timezone.utc)
    threshold = timedelta(minutes=max(settings.slow_run_threshold_minutes, 1))
    candidates = db.query(Run).filter(Run.status.in_(("QUEUED", "RUNNING"))).all()
    alerted = 0
    for run in candidates:
        started = run.started_at or run.created_at
        if not started or now - started < threshold:
            continue
        event_type = "RUN_STALLED" if run.status == "QUEUED" else "RUN_SLOW"
        alerted += notify_run_event(db, run, event_type, step_name=run.current_step)
        logger.warning(
            "pipeline_run_slow_or_stalled",
            run_id=run.id,
            partner_id=run.partner_id,
            status=run.status,
            current_step=run.current_step,
            elapsed_minutes=round((now - started).total_seconds() / 60, 1),
        )
    db.commit()
    return {"checked": len(candidates), "alerts_created": alerted}


def purge_expired_runs(
    db: Session,
    *,
    retention_days: int | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
    requested_by: int | None = None,
) -> dict:
    """Remove expired run PII and objects while retaining non-PII run metadata."""
    now = now or datetime.now(timezone.utc)
    days = max(retention_days if retention_days is not None else settings.retention_days, 1)
    cutoff = now - timedelta(days=days)
    runs = (
        db.query(Run)
        .filter(
            Run.created_at < cutoff,
            Run.status.in_(_TERMINAL_RUN_STATES),
            or_(Run.data_purged.is_(False), Run.data_purged.is_(None)),
        )
        .order_by(Run.created_at)
        .all()
    )
    summary = {"retention_days": days, "cutoff": cutoff.isoformat(), "candidates": len(runs), "purged": 0, "records_removed": 0, "lineage_removed": 0}
    if dry_run:
        return summary

    for run in runs:
        record_count = db.query(ProspectRecord).filter(ProspectRecord.run_id == run.id).count()
        lineage_count = db.query(RecordLineage).filter(RecordLineage.run_id == run.id).count()
        object_keys = {uri for uri in (run.raw_file_uri, run.mail_file_uri, run.rejects_file_uri) if uri}
        object_keys.update(storage_client.list_keys(f"runs/{run.id}"))
        for key in object_keys:
            try:
                storage_client.delete(key)
            except Exception as exc:  # one unavailable object must not prevent DB PII purge
                logger.warning("retention_object_delete_failed", run_id=run.id, error=type(exc).__name__)

        db.query(RecordLineage).filter(RecordLineage.run_id == run.id).delete(synchronize_session=False)
        db.query(ProspectRecord).filter(ProspectRecord.run_id == run.id).delete(synchronize_session=False)
        run.raw_file_name = "PURGED"
        run.raw_file_uri = "PURGED"
        run.mail_file_uri = None
        run.rejects_file_uri = None
        run.intake_rejection_reason = None
        run.failure_reason = None
        run.review_comment = None
        run.data_purged = True
        run.purged_at = now
        log_audit(
            db,
            user_id=requested_by,
            action="DATA_RETENTION_PURGED",
            entity_type="RUN",
            entity_id=run.id,
            new_value={"retention_days": days, "records_removed": record_count, "lineage_removed": lineage_count},
        )
        summary["purged"] += 1
        summary["records_removed"] += record_count
        summary["lineage_removed"] += lineage_count

    db.commit()
    logger.info("retention_purge_completed", **summary)
    return summary
