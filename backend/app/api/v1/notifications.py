"""Authorized notification history endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.security import get_accessible_partner_ids, require_roles
from app.db.models import Notification, Partner, User
from app.db.session import get_db
from app.services.notifications import serialize_notification


router = APIRouter(prefix="/api/v1/notifications", tags=["Notifications"])


@router.get("")
def list_notifications(
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(require_roles("ADMIN", "DATA_OPS", "ANALYST", "READ_ONLY")),
    db: Session = Depends(get_db),
) -> list[dict]:
    query = db.query(Notification).order_by(Notification.created_at.desc())
    if user.role not in {"ADMIN", "DATA_OPS"}:
        allowed = get_accessible_partner_ids(user)
        query = (
            query.filter(Notification.partner_id.in_(allowed))
            if allowed
            else query.filter(Notification.id == -1)
        )
    items = query.limit(limit).all()
    partner_ids = {item.partner_id for item in items}
    partners = {
        partner.id: partner
        for partner in db.query(Partner).filter(Partner.id.in_(partner_ids)).all()
    } if partner_ids else {}
    return [serialize_notification(item, partners.get(item.partner_id)) for item in items]
