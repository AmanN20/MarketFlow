from celery import Celery
from celery.schedules import schedule

from app.core.config import settings

celery_app = Celery(
    "marketflow",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "scan-partner-landings": {
            "task": "marketflow.scan_partner_landings",
            "schedule": schedule(run_every=60.0),
        },
        "monitor-pipeline-runs": {
            "task": "marketflow.monitor_pipeline_runs",
            "schedule": schedule(run_every=60.0),
        },
        "purge-expired-data": {
            "task": "marketflow.purge_expired_data",
            "schedule": schedule(run_every=86400.0),
        },
    },
)


@celery_app.task(name="marketflow.ping")
def ping() -> str:
    """Health-check task for Celery worker verification."""
    return "pong"


@celery_app.task(name="marketflow.process_pipeline", acks_late=True)
def process_pipeline(run_id: str) -> dict:
    """Execute a run in a worker and resume from persisted checkpoints."""
    try:
        from app.services.pipeline_execution import execute_pipeline
        return execute_pipeline(run_id)
    except Exception as exc:
        from app.db.models import Run
        from app.db.session import SessionLocal

        with SessionLocal() as db:
            run = db.get(Run, run_id)
            if run and run.status not in {"COMPLETED", "REJECTED_INTAKE", "REJECTED_BY_USER", "NEEDS_REVIEW", "FAILED"}:
                from app.services.run_reports import prepare_report
                run.status = "FAILED"
                run.failure_reason = f"Pipeline worker failed: {exc}"[:1000]
                db.commit()
                prepare_report(db, run)
        raise


@celery_app.task(name="marketflow.scan_partner_landings")
def scan_partner_landings() -> dict:
    """Discover due partner files and enqueue their asynchronous runs."""
    from app.db.session import SessionLocal
    from app.services.landing_intake import scan_landings

    db = SessionLocal()
    try:
        return scan_landings(db)
    finally:
        db.close()


@celery_app.task(name="marketflow.monitor_pipeline_runs")
def monitor_pipeline_runs() -> dict:
    """Alert on active runs that exceed the configured slow-run threshold."""
    from app.db.session import SessionLocal
    from app.services.observability import monitor_runs

    db = SessionLocal()
    try:
        return monitor_runs(db)
    finally:
        db.close()


@celery_app.task(name="marketflow.purge_expired_data")
def purge_expired_data() -> dict:
    """Purge expired raw files and run-level PII according to retention settings."""
    from app.db.session import SessionLocal
    from app.services.observability import purge_expired_runs

    db = SessionLocal()
    try:
        return purge_expired_runs(db)
    finally:
        db.close()
