from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.security import require_roles
from app.db.models import AuditLog, User
from app.db.session import get_db

router = APIRouter(prefix="/api/v1/audit-logs", tags=["Audit & Compliance"])


@router.get("")
def list_audit_logs(
    user_id: int | None = Query(default=None),
    action: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Read-only, filterable endpoint for immutable audit logs."""
    query = db.query(AuditLog, User).outerjoin(User, AuditLog.user_id == User.id)
    if user_id is not None:
        query = query.filter(AuditLog.user_id == user_id)
    if action:
        query = query.filter(AuditLog.action == action.upper())
    if date_from is not None:
        query = query.filter(AuditLog.timestamp >= datetime.combine(date_from, time.min))
    if date_to is not None:
        # Date filters are inclusive, including the complete end date.
        end_of_date = datetime.combine(date_to + timedelta(days=1), time.min)
        query = query.filter(AuditLog.timestamp < end_of_date)

    logs = (
        query.order_by(AuditLog.timestamp.desc(), AuditLog.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [
        {
            "id": entry.id,
            "timestamp": entry.timestamp.isoformat(),
            "user_id": entry.user_id,
            "user": {
                "id": actor.id,
                "email": actor.email,
                "full_name": actor.full_name,
            } if actor else None,
            "action": entry.action,
            "entity_type": entry.entity_type,
            "entity_id": entry.entity_id,
            "old_value": entry.old_value_json,
            "new_value": entry.new_value_json,
            "checker_id": entry.checker_id,
        }
        for entry, actor in logs
    ]
