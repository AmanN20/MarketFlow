from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, get_accessible_partner_ids, get_current_user, require_roles
from app.db.models import Campaign, Partner, PartnerLayout, ToleranceRule, User
from app.db.session import get_db
from app.services.audit import log_audit

router = APIRouter(prefix="/api/v1/partners", tags=["Partners & Layouts"])


class PartnerCreate(BaseModel):
    code: str
    name: str
    contacts_json: dict = {}
    delivery_schedule_cron: str = "0 6 * * 1"


class PartnerUpdate(BaseModel):
    name: str | None = None
    contacts_json: dict | None = None
    delivery_schedule_cron: str | None = None
    is_active: bool | None = None


class LayoutUpdate(BaseModel):
    file_format: str = "CSV"
    column_map_json: dict[str, str]


@router.get("")
def list_partners(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List partners visible to the current user (enforces multi-partner isolation)."""
    query = db.query(Partner).filter(Partner.is_active.is_(True))
    allowed_ids = get_accessible_partner_ids(current_user)
    if allowed_ids is not None:
        if not allowed_ids:
            return []
        query = query.filter(Partner.id.in_(allowed_ids))
    partners = query.order_by(Partner.id).all()

    results = []
    for p in partners:
        campaigns = db.query(Campaign).filter(Campaign.partner_id == p.id).all()
        results.append({
            "id": p.id,
            "code": p.code,
            "name": p.name,
            "contacts": p.contacts_json,
            "delivery_schedule_cron": p.delivery_schedule_cron,
            "campaigns": [{"id": c.id, "name": c.name, "product_code": c.product_code} for c in campaigns],
        })
    return results


@router.post("", status_code=status.HTTP_201_CREATED)
def create_partner(
    payload: PartnerCreate,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    """Onboard a new partner (Admin only)."""
    if db.query(Partner).filter(Partner.code == payload.code).first():
        raise HTTPException(status_code=400, detail="Partner code already exists")

    partner = Partner(
        code=payload.code,
        name=payload.name,
        contacts_json=payload.contacts_json,
        delivery_schedule_cron=payload.delivery_schedule_cron,
    )
    db.add(partner)
    db.flush()
    log_audit(
        db,
        user_id=current_user.id,
        action="PARTNER_CREATED",
        entity_type="PARTNER",
        entity_id=partner.id,
        new_value={"code": partner.code, "name": partner.name},
    )
    db.commit()
    return {"id": partner.id, "code": partner.code, "name": partner.name}


@router.put("/{partner_id}")
def update_partner(
    partner_id: int,
    payload: PartnerUpdate,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    """Update partner configuration and record a non-PII change snapshot."""
    partner = db.query(Partner).filter(Partner.id == partner_id).first()
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    old_value = {
        "name": partner.name,
        "delivery_schedule_cron": partner.delivery_schedule_cron,
        "is_active": partner.is_active,
    }
    for field in ("name", "contacts_json", "delivery_schedule_cron", "is_active"):
        value = getattr(payload, field)
        if value is not None:
            setattr(partner, field, value)

    new_value = {
        "name": partner.name,
        "delivery_schedule_cron": partner.delivery_schedule_cron,
        "is_active": partner.is_active,
    }
    log_audit(
        db,
        user_id=current_user.id,
        action="PARTNER_UPDATED",
        entity_type="PARTNER",
        entity_id=partner.id,
        old_value=old_value,
        new_value=new_value,
    )
    db.commit()
    return {
        "id": partner.id,
        "code": partner.code,
        "name": partner.name,
        "is_active": partner.is_active,
    }


@router.get("/{partner_id}/layout")
def get_partner_layout(
    partner_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    enforce_partner_scope(current_user, partner_id)
    layout = (
        db.query(PartnerLayout)
        .filter(PartnerLayout.partner_id == partner_id, PartnerLayout.is_active.is_(True))
        .order_by(PartnerLayout.version.desc())
        .first()
    )
    if not layout:
        raise HTTPException(status_code=404, detail="Active layout not found")
    return {
        "partner_id": partner_id,
        "version": layout.version,
        "file_format": layout.file_format,
        "column_map": layout.column_map_json,
    }


@router.put("/{partner_id}/layout")
def update_partner_layout(
    partner_id: int,
    payload: LayoutUpdate,
    current_user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    enforce_partner_scope(current_user, partner_id)
    prev = (
        db.query(PartnerLayout)
        .filter(PartnerLayout.partner_id == partner_id, PartnerLayout.is_active.is_(True))
        .first()
    )
    next_version = (prev.version + 1) if prev else 1
    if prev:
        prev.is_active = False

    new_layout = PartnerLayout(
        partner_id=partner_id,
        version=next_version,
        file_format=payload.file_format,
        column_map_json=payload.column_map_json,
        is_active=True,
    )
    db.add(new_layout)
    log_audit(
        db,
        user_id=current_user.id,
        action="LAYOUT_UPDATED",
        entity_type="PARTNER_LAYOUT",
        entity_id=partner_id,
        old_value=prev.column_map_json if prev else None,
        new_value=payload.column_map_json,
    )
    db.commit()
    return {"partner_id": partner_id, "version": next_version, "column_map": payload.column_map_json}


@router.get("/{partner_id}/tolerances")
def get_partner_tolerances(
    partner_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    enforce_partner_scope(current_user, partner_id)
    rules = (
        db.query(ToleranceRule)
        .filter((ToleranceRule.partner_id == partner_id) | (ToleranceRule.partner_id.is_(None)))
        .all()
    )
    return [
        {
            "id": r.id,
            "partner_id": r.partner_id,
            "step_name": r.step_name,
            "metric_name": r.metric_name,
            "warn_threshold_pct": r.warn_threshold_pct,
            "stop_threshold_pct": r.stop_threshold_pct,
        }
        for r in rules
    ]
