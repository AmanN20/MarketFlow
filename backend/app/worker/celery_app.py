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
    },
)


@celery_app.task(name="marketflow.ping")
def ping() -> str:
    """Health-check task for Celery worker verification."""
    return "pong"


@celery_app.task(name="marketflow.process_pipeline", acks_late=True)
def process_pipeline(run_id: str) -> dict:
    """Execute a run in a worker and resume from persisted checkpoints."""
    from app.services.pipeline_execution import execute_pipeline

    return execute_pipeline(run_id)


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
