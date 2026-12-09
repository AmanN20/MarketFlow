"""Immutable append-only audit logging service."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AuditLog


_SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "token",
    "access_token",
    "secret",
    "ssn",
    "first_name",
    "last_name",
    "full_name",
    "address_1",
    "address_2",
    "dob",
    "date_of_birth",
    "zip",
    "zip_code",
}


def sanitize_audit_value(value: Any) -> Any:
    """Return a JSON-safe audit snapshot without unnecessary PII or secrets."""
    if isinstance(value, Mapping):
        return {
            str(key): (
                "[REDACTED]"
                if str(key).lower() in _SENSITIVE_KEYS
                else sanitize_audit_value(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [sanitize_audit_value(item) for item in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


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
        old_value_json=sanitize_audit_value(old_value),
        new_value_json=sanitize_audit_value(new_value),
        checker_id=checker_id,
    )
    db.add(entry)
    db.flush()
    return entry
