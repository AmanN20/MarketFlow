"""PII-free run notifications and durable delivery history."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import Notification, Partner, Run, User
from app.services.run_reports import prepare_report


def _authorized_recipients(db: Session, partner_id: int) -> list[User]:
    recipients: list[User] = []
    for user in db.query(User).filter(User.is_active.is_(True)).all():
        if user.role in {"ADMIN", "DATA_OPS"} or partner_id in user.partner_ids:
            recipients.append(user)
    return recipients


def _payload(run: Run, event_type: str, step_name: str | None) -> dict:
    return {
        "run_id": run.id,
        "partner_id": run.partner_id,
        "campaign_id": run.campaign_id,
        "status": run.status,
        "event_type": event_type,
        "step_name": step_name,
    }


def _has_delivery(
    db: Session, *, run_id: str, event_key: str, channel: str, user_id: int | None
) -> bool:
    query = db.query(Notification).filter(
        Notification.run_id == run_id,
        Notification.event_key == event_key,
        Notification.channel == channel,
    )
    if user_id is None:
        query = query.filter(Notification.user_id.is_(None))
    else:
        query = query.filter(Notification.user_id == user_id)
    return query.first() is not None


def notify_run_event(
    db: Session, run: Run, event_type: str, *, step_name: str | None = None
) -> int:
    """Persist one idempotent in-app notification per authorized recipient."""
    if event_type in {"RUN_COMPLETED", "RUN_FAILED", "RUN_REJECTED"}:
        prepare_report(db, run)
    event_key = f"{event_type}:{step_name or 'RUN'}"
    payload = _payload(run, event_type, step_name)
    now = datetime.now(timezone.utc)
    created = 0
    for user in _authorized_recipients(db, run.partner_id):
        if _has_delivery(db, run_id=run.id, event_key=event_key, channel="IN_APP", user_id=user.id):
            continue
        db.add(
            Notification(
                user_id=user.id,
                run_id=run.id,
                partner_id=run.partner_id,
                event_key=event_key,
                event_type=event_type,
                channel="IN_APP",
                status="SENT",
                payload_json=payload,
                created_at=now,
                delivered_at=now,
            )
        )
        created += 1

    webhook = settings.notification_webhook_url.strip()
    if webhook and not _has_delivery(
        db, run_id=run.id, event_key=event_key, channel="WEBHOOK", user_id=None
    ):
        notification = Notification(
            user_id=None,
            run_id=run.id,
            partner_id=run.partner_id,
            event_key=event_key,
            event_type=event_type,
            channel="WEBHOOK",
            status="QUEUED",
            payload_json=payload,
            created_at=now,
        )
        db.add(notification)
        db.flush()
        try:
            response = httpx.post(webhook, json=payload, timeout=5.0)
            response.raise_for_status()
            notification.status = "SENT"
            notification.delivered_at = datetime.now(timezone.utc)
        except Exception as exc:  # delivery failure must not fail the pipeline
            notification.status = "FAILED"
            notification.error_message = str(exc)[:500]
        created += 1
    return created


def serialize_notification(item: Notification, partner: Partner | None = None) -> dict:
    return {
        "id": item.id,
        "run_id": item.run_id,
        "partner_id": item.partner_id,
        "partner_name": partner.name if partner else None,
        "partner_code": partner.code if partner else None,
        "event_type": item.event_type,
        "channel": item.channel,
        "status": item.status,
        "payload": item.payload_json,
        "error_message": item.error_message,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "delivered_at": item.delivered_at.isoformat() if item.delivered_at else None,
    }
