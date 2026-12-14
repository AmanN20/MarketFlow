from datetime import datetime, timezone

from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, get_accessible_partner_ids, get_current_user, require_roles
from app.db.models import ApprovalRequest, Campaign, Partner, PartnerLayout, RulesetVersion, ToleranceRule, User
from app.db.session import get_db
from app.services.audit import log_audit
from app.services.rulesets import published_ruleset_for

router = APIRouter(prefix="/api/v1/partners", tags=["Partners & Layouts"])


class PartnerCreate(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=200)
    contacts_json: dict = {}
    delivery_schedule_cron: str = "0 6 * * 1"
    landing_prefix: str | None = None

    @field_validator("code", "name")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank")
        return value

    @field_validator("delivery_schedule_cron")
    @classmethod
    def validate_schedule(cls, value: str) -> str:
        value = value.strip()
        if not value or not croniter.is_valid(value):
            raise ValueError("delivery_schedule_cron must be a valid cron expression")
        return value


class PartnerUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=2, max_length=64)
    name: str | None = None
    contacts_json: dict | None = None
    delivery_schedule_cron: str | None = None
    landing_prefix: str | None = None
    is_active: bool | None = None

    @field_validator("delivery_schedule_cron")
    @classmethod
    def validate_schedule(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value or not croniter.is_valid(value):
            raise ValueError("delivery_schedule_cron must be a valid cron expression")
        return value


class ToleranceInput(BaseModel):
    step_name: str = Field(min_length=1, max_length=64)
    metric_name: str = Field(default="reject_rate", min_length=1, max_length=64)
    warn_threshold_pct: float = Field(ge=0, le=100)
    stop_threshold_pct: float = Field(ge=0, le=100)

    @field_validator("step_name")
    @classmethod
    def trim_step_name(cls, value: str) -> str:
        value = value.strip().upper()
        if not value:
            raise ValueError("Value cannot be blank")
        return value

    @field_validator("metric_name")
    @classmethod
    def trim_metric_name(cls, value: str) -> str:
        value = value.strip().lower()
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


from app.services.file_intake import IntakeSettings, LayoutIntakePolicy, policy_for


class LayoutUpdate(BaseModel):
    intake: IntakeSettings | None = None
    file_format: str = "CSV"
    column_map_json: dict[str, str] = {}
    source_layout_id: int | None = None


class LayoutDecision(BaseModel):
    decision: str
    comment: str = Field(min_length=1, max_length=1000)

    @field_validator("decision")
    @classmethod
    def valid_decision(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in {"APPROVE", "REJECT"}:
            raise ValueError("Decision must be APPROVE or REJECT")
        return value


DEFAULT_LAYOUT_REQUIRED_FIELDS = {"first_name", "last_name", "address_1", "city", "state", "zip"}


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
        "landing_prefix": partner.landing_prefix or f"landing/{partner.code}",
        "is_active": partner.is_active,
        "created_at": partner.created_at.isoformat(),
        "campaigns": [{"id": c.id, "name": c.name, "product_code": c.product_code} for c in campaigns],
        "layout": {
            "id": active_layout.id,
            "name": active_layout.partner.name, "display_name": active_layout.display_name, "version": active_layout.version,
            "file_format": active_layout.file_format,
            "column_map": active_layout.column_map_json,
        } if active_layout else None,
    }
    if include_details:
        result["tolerances"] = _get_tolerance_rows(db, partner.id)
    return result


def _get_tolerance_rows(db: Session, partner_id: int) -> list[dict]:
    now = datetime.now(timezone.utc)
    threshold_versions = db.query(RulesetVersion).filter(
        RulesetVersion.status == "PUBLISHED", RulesetVersion.is_active.is_(True),
        RulesetVersion.section_key == "TOLERANCE", RulesetVersion.effective_from <= now,
        (RulesetVersion.effective_to.is_(None)) | (RulesetVersion.effective_to > now),
    ).order_by(RulesetVersion.effective_from.desc(), RulesetVersion.version_number.desc())
    selected_version = threshold_versions.filter(RulesetVersion.partner_id == partner_id).first()
    if selected_version is None:
        selected_version = threshold_versions.filter(RulesetVersion.partner_id.is_(None)).first()
    if selected_version is None:
        selected_version = published_ruleset_for(db, partner_id=partner_id)
    if selected_version is None:
        return []
    rules = db.query(ToleranceRule).filter(
        ToleranceRule.ruleset_version_id == selected_version.id,
        (ToleranceRule.partner_id == partner_id) | ToleranceRule.partner_id.is_(None),
    ).order_by(ToleranceRule.step_name, ToleranceRule.partner_id.desc().nullslast()).all()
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
    current_user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List approved active layouts available for reuse by the current user."""
    query = (
        db.query(PartnerLayout, Partner)
        .join(Partner, Partner.id == PartnerLayout.partner_id)
        .filter(PartnerLayout.is_active.is_(True))
        .order_by(Partner.code, PartnerLayout.version.desc())
    )
    allowed = get_accessible_partner_ids(current_user)
    if allowed is not None:
        query = query.filter(PartnerLayout.partner_id.in_(allowed)) if allowed else query.filter(PartnerLayout.id == -1)
    layouts = query.all()
    return [
        {
            "id": layout.id,
            "partner_id": partner.id,
            "partner_code": partner.code,
            "partner_name": partner.name,
            "name": layout.partner.name, "display_name": layout.display_name, "version": layout.version,
            "file_format": layout.file_format,
            "intake": policy_for(db, layout),
            "column_map": layout.column_map_json,
        }
        for layout, partner in layouts
    ]


def _validate_layout_payload(payload: LayoutUpdate, required_fields: set[str] | None = None) -> None:
    if payload.file_format.upper() not in {"CSV", "XLSX", "FIXED"}:
        raise HTTPException(status_code=400, detail="file_format must be CSV, XLSX, or FIXED")
    if payload.source_layout_id is None and not payload.column_map_json:
        raise HTTPException(status_code=400, detail="Provide a source_layout_id or a custom column_map_json")
    if any(not source.strip() or not target.strip() for source, target in payload.column_map_json.items()):
        raise HTTPException(status_code=400, detail="Layout source and standard field names cannot be blank")
    targets = list(payload.column_map_json.values())
    if len(targets) != len(set(targets)):
        raise HTTPException(status_code=400, detail="Each standard field may have only one source column")
    if payload.source_layout_id is None:
        missing = sorted((required_fields or DEFAULT_LAYOUT_REQUIRED_FIELDS) - set(targets))
        if missing:
            raise HTTPException(status_code=400, detail=f"Layout is missing mandatory standard fields: {', '.join(missing)}")


def _required_layout_fields(db: Session, partner_id: int) -> set[str]:
    ruleset = published_ruleset_for(db, partner_id=partner_id)
    configured = (ruleset.validation_rules_json or {}).get("required_fields") if ruleset else None
    return set(configured or DEFAULT_LAYOUT_REQUIRED_FIELDS)


def _get_source_layout(db: Session, user: User, source_layout_id: int | None) -> PartnerLayout | None:
    if source_layout_id is None:
        return None
    source = db.query(PartnerLayout).filter(PartnerLayout.id == source_layout_id, PartnerLayout.is_active.is_(True)).first()
    if not source:
        raise HTTPException(status_code=400, detail="Approved reusable layout not found")
    enforce_partner_scope(user, source.partner_id)
    return source


def _apply_layout(db: Session, partner: Partner, payload: LayoutUpdate, user: User) -> PartnerLayout:
    db.query(Partner.id).filter_by(id=partner.id).with_for_update().one()
    source = _get_source_layout(db, user, payload.source_layout_id)
    settings = payload.intake.model_dump() if payload.intake else policy_for(db, source)
    if settings:
        mapping = source.column_map_json if source else payload.column_map_json
        fmt = source.file_format if source else payload.file_format.upper()
        if fmt not in ("CSV", "XLSX"):
            raise HTTPException(422, "Choose a CSV or XLSX layout.")
    previous = db.query(PartnerLayout).filter(PartnerLayout.partner_id == partner.id, PartnerLayout.is_active.is_(True)).first()
    next_version = (previous.version + 1) if previous else 1
    if previous:
        previous.is_active = False
    new_layout = PartnerLayout(
        partner_id=partner.id,
        name=partner.name[:120],
        version=next_version,
        file_format=source.file_format if source else payload.file_format.upper(),
        column_map_json=source.column_map_json if source else payload.column_map_json,
        is_active=True,
    )
    db.add(new_layout)
    db.flush()
    if settings:
        db.add(LayoutIntakePolicy(layout_id=new_layout.id, settings=settings))
    log_audit(
        db,
        user_id=user.id,
        action="LAYOUT_ACTIVATED",
        entity_type="PARTNER_LAYOUT",
        entity_id=new_layout.id,
        old_value={"layout_id": previous.id, "version": previous.version} if previous else None,
        new_value={"partner_id": partner.id, "version": next_version, "source_layout_id": payload.source_layout_id, "column_map": new_layout.column_map_json},
    )
    return new_layout


@router.get("/layout-requests")
def list_layout_requests(
    current_user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> list[dict]:
    query = db.query(ApprovalRequest).filter(ApprovalRequest.entity_type == "PARTNER_LAYOUT").order_by(ApprovalRequest.created_at.desc())
    if current_user.role != "ADMIN":
        query = query.filter(ApprovalRequest.maker_id == current_user.id)
    results = []
    for request in query.all():
        payload = request.payload_json or {}
        partner_id = int(request.entity_id)
        allowed = get_accessible_partner_ids(current_user)
        if allowed is not None and partner_id not in allowed:
            continue
        results.append({"id": request.id, "partner_id": partner_id, "payload": payload, "status": request.status, "maker_id": request.maker_id, "checker_id": request.checker_id, "comment": request.comment, "created_at": request.created_at.isoformat(), "decided_at": request.decided_at.isoformat() if request.decided_at else None})
    return results


@router.post("/layout-requests/{request_id}/decide")
def decide_layout_request(
    request_id: int,
    payload: LayoutDecision,
    admin: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    request = db.query(ApprovalRequest).filter(ApprovalRequest.id == request_id, ApprovalRequest.entity_type == "PARTNER_LAYOUT").first()
    if not request:
        raise HTTPException(status_code=404, detail="Layout approval request not found")
    if request.status != "PENDING":
        raise HTTPException(status_code=400, detail="Layout approval request is already decided")
    if request.maker_id == admin.id:
        raise HTTPException(status_code=403, detail="Maker cannot approve their own layout request")
    partner = db.query(Partner).filter(Partner.id == int(request.entity_id)).first()
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")
    request.status = "APPROVED" if payload.decision == "APPROVE" else "REJECTED"
    request.checker_id = admin.id
    request.comment = payload.comment
    request.decided_at = datetime.now(timezone.utc)
    if payload.decision == "APPROVE":
        request_payload = request.payload_json or {}
        layout_payload = LayoutUpdate(**request_payload)
        _validate_layout_payload(layout_payload, _required_layout_fields(db, partner.id))
        _apply_layout(db, partner, layout_payload, admin)
    log_audit(db, user_id=admin.id, action="LAYOUT_REQUEST_DECIDED", entity_type="APPROVAL_REQUEST", entity_id=request.id, new_value={"decision": request.status, "comment": payload.comment, "maker_id": request.maker_id})
    db.commit()
    return {"id": request.id, "status": request.status, "checker_id": request.checker_id, "comment": request.comment}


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
        landing_prefix=payload.landing_prefix or f"landing/{payload.code}",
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
        "landing_prefix": partner.landing_prefix or f"landing/{partner.code}",
        "is_active": partner.is_active,
        "contacts_configured": bool(partner.contacts_json),
    }
    if payload.code is not None and payload.code != partner.code:
        duplicate = db.query(Partner).filter(Partner.code == payload.code, Partner.id != partner_id).first()
        if duplicate:
            raise HTTPException(status_code=400, detail="Partner code already exists")
        partner.code = payload.code.strip()
    for field in ("name", "contacts_json", "delivery_schedule_cron", "landing_prefix", "is_active"):
        value = getattr(payload, field)
        if value is not None:
            setattr(partner, field, value)

    new_value = {
        "code": partner.code,
        "name": partner.name,
        "delivery_schedule_cron": partner.delivery_schedule_cron,
        "landing_prefix": partner.landing_prefix or f"landing/{partner.code}",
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
        "name": layout.partner.name, "display_name": layout.display_name, "version": layout.version,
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
    partner = db.query(Partner).filter(Partner.id == partner_id).first()
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")
    _validate_layout_payload(payload, _required_layout_fields(db, partner.id))
    if current_user.role == "DATA_OPS":
        request = ApprovalRequest(
            entity_type="PARTNER_LAYOUT",
            entity_id=str(partner_id),
            payload_json=payload.model_dump(),
            status="PENDING",
            maker_id=current_user.id,
        )
        db.add(request)
        db.flush()
        log_audit(db, user_id=current_user.id, action="LAYOUT_REQUEST_SUBMITTED", entity_type="APPROVAL_REQUEST", entity_id=request.id, new_value={"partner_id": partner_id, "source_layout_id": payload.source_layout_id})
        db.commit()
        return {"request_id": request.id, "partner_id": partner_id, "status": request.status, "message": "Layout submitted for Admin approval"}

    new_layout = _apply_layout(db, partner, payload, current_user)
    db.commit()
    return {
        "partner_id": partner_id,
        "layout_id": new_layout.id,
        "name": new_layout.partner.name, "display_name": new_layout.display_name, "version": new_layout.version,
        "file_format": new_layout.file_format,
        "column_map": new_layout.column_map_json,
        "status": "ACTIVE",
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
    ruleset = published_ruleset_for(db, partner_id=partner_id)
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
