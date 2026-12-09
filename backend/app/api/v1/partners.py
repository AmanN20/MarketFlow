from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, get_accessible_partner_ids, get_current_user, require_roles
from app.db.models import Campaign, Partner, PartnerLayout, RulesetVersion, ToleranceRule, User
from app.db.session import get_db
from app.services.audit import log_audit

router = APIRouter(prefix="/api/v1/partners", tags=["Partners & Layouts"])


class PartnerCreate(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=200)
    contacts_json: dict = {}
    delivery_schedule_cron: str = "0 6 * * 1"

    @field_validator("code", "name")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank")
        return value


class PartnerUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=2, max_length=64)
    name: str | None = None
    contacts_json: dict | None = None
    delivery_schedule_cron: str | None = None
    is_active: bool | None = None


class ToleranceInput(BaseModel):
    step_name: str = Field(min_length=1, max_length=64)
    metric_name: str = Field(default="reject_rate", min_length=1, max_length=64)
    warn_threshold_pct: float = Field(ge=0, le=100)
    stop_threshold_pct: float = Field(ge=0, le=100)

    @field_validator("step_name", "metric_name")
    @classmethod
    def trim_rule_text(cls, value: str) -> str:
        value = value.strip().upper()
        if not value:
            raise ValueError("Value cannot be blank")
        return value

    @field_validator("stop_threshold_pct")
    @classmethod
    def stop_must_be_at_least_warn(cls, value: float, info):
        warn = info.data.get("warn_threshold_pct")
        if warn is not None and value < warn:
            raise ValueError("Stop threshold must be greater than or equal to warn threshold")
        return value


class ToleranceUpdate(BaseModel):
    rules: list[ToleranceInput] = Field(default_factory=list)


class LayoutUpdate(BaseModel):
    file_format: str = "CSV"
    column_map_json: dict[str, str] = {}
    source_layout_id: int | None = None


@router.get("")
def list_partners(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List partners visible to the current user (enforces multi-partner isolation)."""
    query = db.query(Partner)
    if current_user.role != "ADMIN":
        query = query.filter(Partner.is_active.is_(True))
    allowed_ids = get_accessible_partner_ids(current_user)
    if allowed_ids is not None:
        if not allowed_ids:
            return []
        query = query.filter(Partner.id.in_(allowed_ids))
    partners = query.order_by(Partner.id).all()

    results = []
    for p in partners:
        results.append(_serialize_partner(db, p, include_details=False))
    return results


def _serialize_partner(db: Session, partner: Partner, *, include_details: bool) -> dict:
    campaigns = db.query(Campaign).filter(Campaign.partner_id == partner.id).all()
    active_layout = (
        db.query(PartnerLayout)
        .filter(PartnerLayout.partner_id == partner.id, PartnerLayout.is_active.is_(True))
        .order_by(PartnerLayout.version.desc())
        .first()
    )
    result = {
        "id": partner.id,
        "code": partner.code,
        "name": partner.name,
        "contacts": partner.contacts_json or {},
        "delivery_schedule_cron": partner.delivery_schedule_cron,
        "is_active": partner.is_active,
        "created_at": partner.created_at.isoformat(),
        "campaigns": [{"id": c.id, "name": c.name, "product_code": c.product_code} for c in campaigns],
        "layout": {
            "id": active_layout.id,
            "version": active_layout.version,
            "file_format": active_layout.file_format,
            "column_map": active_layout.column_map_json,
        } if active_layout else None,
    }
    if include_details:
        result["tolerances"] = _get_tolerance_rows(db, partner.id)
    return result


def _get_tolerance_rows(db: Session, partner_id: int) -> list[dict]:
    rules = (
        db.query(ToleranceRule)
        .filter((ToleranceRule.partner_id == partner_id) | (ToleranceRule.partner_id.is_(None)))
        .order_by(ToleranceRule.step_name, ToleranceRule.partner_id.desc().nullslast())
        .all()
    )
    partner_rules = {(r.step_name, r.metric_name) for r in rules if r.partner_id == partner_id}
    return [
        {
            "id": r.id,
            "partner_id": r.partner_id,
            "step_name": r.step_name,
            "metric_name": r.metric_name,
            "warn_threshold_pct": r.warn_threshold_pct,
            "stop_threshold_pct": r.stop_threshold_pct,
            "is_partner_override": r.partner_id == partner_id,
            "is_effective": r.partner_id == partner_id or (r.step_name, r.metric_name) not in partner_rules,
        }
        for r in rules
    ]


@router.get("/layouts")
def list_reusable_layouts(
    _: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List active layouts that an Admin can reuse during partner onboarding."""
    layouts = (
        db.query(PartnerLayout, Partner)
        .join(Partner, Partner.id == PartnerLayout.partner_id)
        .filter(PartnerLayout.is_active.is_(True))
        .order_by(Partner.code, PartnerLayout.version.desc())
        .all()
    )
    return [
        {
            "id": layout.id,
            "partner_id": partner.id,
            "partner_code": partner.code,
            "partner_name": partner.name,
            "version": layout.version,
            "file_format": layout.file_format,
            "column_map": layout.column_map_json,
        }
        for layout, partner in layouts
    ]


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
    return _serialize_partner(db, partner, include_details=True)


@router.get("/{partner_id}")
def get_partner(
    partner_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    enforce_partner_scope(current_user, partner_id)
    partner = db.query(Partner).filter(Partner.id == partner_id).first()
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")
    return _serialize_partner(db, partner, include_details=True)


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
        "code": partner.code,
        "name": partner.name,
        "delivery_schedule_cron": partner.delivery_schedule_cron,
        "is_active": partner.is_active,
        "contacts_configured": bool(partner.contacts_json),
    }
    if payload.code is not None and payload.code != partner.code:
        duplicate = db.query(Partner).filter(Partner.code == payload.code, Partner.id != partner_id).first()
        if duplicate:
            raise HTTPException(status_code=400, detail="Partner code already exists")
        partner.code = payload.code.strip()
    for field in ("name", "contacts_json", "delivery_schedule_cron", "is_active"):
        value = getattr(payload, field)
        if value is not None:
            setattr(partner, field, value)

    new_value = {
        "code": partner.code,
        "name": partner.name,
        "delivery_schedule_cron": partner.delivery_schedule_cron,
        "is_active": partner.is_active,
        "contacts_configured": bool(partner.contacts_json),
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
    if not db.query(Partner).filter(Partner.id == partner_id).first():
        raise HTTPException(status_code=404, detail="Partner not found")
    source = None
    if payload.source_layout_id is not None:
        source = db.query(PartnerLayout).filter(
            PartnerLayout.id == payload.source_layout_id,
            PartnerLayout.is_active.is_(True),
        ).first()
        if not source:
            raise HTTPException(status_code=400, detail="Reusable layout not found")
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
        file_format=source.file_format if source else payload.file_format,
        column_map_json=source.column_map_json if source else payload.column_map_json,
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
        new_value={"source_layout_id": payload.source_layout_id, "column_map": new_layout.column_map_json},
    )
    db.commit()
    return {
        "partner_id": partner_id,
        "version": next_version,
        "file_format": new_layout.file_format,
        "column_map": new_layout.column_map_json,
    }


@router.get("/{partner_id}/tolerances")
def get_partner_tolerances(
    partner_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    enforce_partner_scope(current_user, partner_id)
    return _get_tolerance_rows(db, partner_id)


@router.put("/{partner_id}/tolerances")
def update_partner_tolerances(
    partner_id: int,
    payload: ToleranceUpdate,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Create or update partner-specific tolerance overrides for the active ruleset."""
    partner = db.query(Partner).filter(Partner.id == partner_id).first()
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")
    ruleset = db.query(RulesetVersion).filter(RulesetVersion.is_active.is_(True)).order_by(RulesetVersion.id.desc()).first()
    if not ruleset:
        raise HTTPException(status_code=400, detail="No active ruleset is configured")

    old_value = _get_tolerance_rows(db, partner_id)
    for item in payload.rules:
        rule = db.query(ToleranceRule).filter(
            ToleranceRule.partner_id == partner_id,
            ToleranceRule.ruleset_version_id == ruleset.id,
            ToleranceRule.step_name == item.step_name,
            ToleranceRule.metric_name == item.metric_name,
        ).first()
        if rule:
            rule.warn_threshold_pct = item.warn_threshold_pct
            rule.stop_threshold_pct = item.stop_threshold_pct
        else:
            db.add(ToleranceRule(
                ruleset_version_id=ruleset.id,
                partner_id=partner_id,
                step_name=item.step_name,
                metric_name=item.metric_name,
                warn_threshold_pct=item.warn_threshold_pct,
                stop_threshold_pct=item.stop_threshold_pct,
            ))
    db.flush()
    new_value = _get_tolerance_rows(db, partner_id)
    log_audit(
        db,
        user_id=current_user.id,
        action="PARTNER_TOLERANCES_UPDATED",
        entity_type="PARTNER",
        entity_id=partner_id,
        old_value={"tolerances": old_value},
        new_value={"tolerances": new_value},
    )
    db.commit()
    return new_value
