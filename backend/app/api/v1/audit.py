from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.security import require_roles
from app.db.models import AuditLog, User
from app.db.session import get_db

router = APIRouter(prefix="/api/v1/audit-logs", tags=["Audit & Compliance"])


@router.get("")
def list_audit_logs(
    limit: int = 100,
    _: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Read-only endpoint for immutable audit logs."""
    logs = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 500)).all()
    return [
        {
            "id": entry.id,
            "timestamp": entry.timestamp.isoformat(),
            "user_id": entry.user_id,
            "action": entry.action,
            "entity_type": entry.entity_type,
            "entity_id": entry.entity_id,
            "old_value": entry.old_value_json,
            "new_value": entry.new_value_json,
            "checker_id": entry.checker_id,
        }
        for entry in logs
    ]
