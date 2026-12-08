"""Immutable append-only audit logging service."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.models import AuditLog


def log_audit(
    db: Session,
    *,
    user_id: int | None,
    action: str,
    entity_type: str,
    entity_id: str | int,
    old_value: dict | None = None,
    new_value: dict | None = None,
    checker_id: int | None = None,
) -> AuditLog:
    """Append an immutable entry to audit_logs."""
    entry = AuditLog(
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        old_value_json=old_value,
        new_value_json=new_value,
        checker_id=checker_id,
    )
    db.add(entry)
    db.flush()
    return entry
