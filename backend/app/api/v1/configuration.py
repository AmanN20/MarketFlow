"""Admin APIs for versioned reference data and business rules."""

from __future__ import annotations

from datetime import datetime, timezone
import io
import json
import math
import re
from pathlib import PurePath

import polars as pl
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, get_accessible_partner_ids, require_roles
from app.db.models import (
    Campaign,
    ClientSuppressionRecord,
    DeceasedRecord,
    DoNotMailRecord,
    InactiveBankCustomer,
    Policyholder,
    Partner,
    ApprovalRequest,
    PriorResponder,
    ReferenceVersion,
    RulesetVersion,
    SuppressionRule,
    ToleranceRule,
    User,
)
from app.db.session import get_db
from app.services.audit import log_audit
from app.services.storage import storage_client
from app.services.rulesets import published_ruleset_for
from app.services.reference_scope import GLOBAL_SAFEGUARD_TYPES, NEW_RUN_SUPPRESSION_TYPES, PRODUCT_SCOPED_TYPES, client_suppression_owner

router = APIRouter(prefix="/api/v1", tags=["Rules & Reference Data"])
RULESET_SECTIONS = {"ALL", "VALIDATION", "HYGIENE", "MATCHING", "SCORING", "TOLERANCE"}

REFERENCE_REQUIREMENTS = {
    "CASS": {"address_std", "city_std", "state", "zip5", "zip4", "dpv_status"},
    "NCOA": {"last_name_std", "old_address_std", "old_zip5", "new_address_std", "new_city_std", "new_state", "new_zip5", "new_zip4", "move_date"},
    "SUPPRESSION": {"list_type", "first_name_std", "last_name_std", "address_std", "zip5", "added_date"},
    "POLICYHOLDERS": {"policy_number", "first_name", "last_name", "address_std", "zip5"},
    "DECEASED": {"first_name", "last_name", "address_std", "zip5", "date_of_death"},
    "INACTIVE_BANK_CUSTOMERS": {"customer_id", "first_name", "last_name", "address_std", "zip5", "customer_status"},
    "DO_NOT_MAIL": {"first_name", "last_name", "address_std", "zip5"},
    "PRIOR_RESPONDERS": {"first_name", "last_name", "address_std", "zip5", "response_date"},
    "CLIENT_SUPPRESSION": {"first_name", "last_name", "address_std", "zip5"},
}

EXCLUSION_TYPES = {"POLICYHOLDERS", "DECEASED", "INACTIVE_BANK_CUSTOMERS", "DO_NOT_MAIL", "PRIOR_RESPONDERS", "CLIENT_SUPPRESSION"}
EXCLUSION_MODELS = {"POLICYHOLDERS": Policyholder, "DECEASED": DeceasedRecord, "INACTIVE_BANK_CUSTOMERS": InactiveBankCustomer, "DO_NOT_MAIL": DoNotMailRecord, "PRIOR_RESPONDERS": PriorResponder, "CLIENT_SUPPRESSION": ClientSuppressionRecord}


def _normalized_dataset_name(value: str) -> str:
    name = " ".join(value.upper().split())
    if not name or len(name) > 120 or not re.fullmatch(r"[A-Z0-9][A-Z0-9 _.-]*", name):
        raise HTTPException(status_code=400, detail="List name must be 1-120 letters, numbers, spaces, dots, underscores, or hyphens")
    return name


def _validated_product_code(db: Session, value: str | None) -> str | None:
    code = value.strip().upper() if value else None
    if code and not db.query(Campaign.id).filter(func.upper(func.trim(Campaign.product_code)) == code).first():
        raise HTTPException(status_code=400, detail="Product code does not belong to an existing campaign")
    return code


class RulesetTolerancePayload(BaseModel):
    step_name: str = Field(min_length=1, max_length=64)
    metric_name: str = Field(default="reject_rate", min_length=1, max_length=64)
    warn_threshold_pct: float = Field(ge=0, le=100)
    stop_threshold_pct: float = Field(ge=0, le=100)

    @field_validator("step_name")
    @classmethod
    def normalize_step(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("step_name cannot be blank")
        return normalized

    @field_validator("metric_name")
    @classmethod
    def validate_metric(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"reject_rate", "change_rate"}:
            raise ValueError("metric_name must be reject_rate or change_rate")
        return normalized

    @field_validator("stop_threshold_pct")
    @classmethod
    def stop_at_least_warn(cls, value: float, info) -> float:
        warn = info.data.get("warn_threshold_pct")
        if warn is not None and value < warn:
            raise ValueError("Stop threshold must be at least the warning threshold")
        return value


class RulesetPayload(BaseModel):
    @field_validator("validation_rules")
    @classmethod
    def check_phase_rules(cls, value):
        from app.services.phase_rules import phase_rules
        phase_rules.validate_python(value.get("phase_rules", []))
        return value

    validation_rules: dict = Field(default_factory=dict)
    hygiene_rules: dict = Field(default_factory=dict)
    match_key_config: dict = Field(default_factory=dict)
    scoring_config: dict = Field(default_factory=dict)
    tolerance_rules: list[RulesetTolerancePayload] = Field(default_factory=list)
    section_key: str = "ALL"
    partner_id: int | None = Field(default=None, gt=0)
    effective_from: datetime | None = None
    effective_to: datetime | None = None

    @field_validator("validation_rules", "hygiene_rules", "match_key_config", "scoring_config", mode="before")
    @classmethod
    def accept_json_object_text(cls, value: object) -> object:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError("Rules must contain a valid JSON object") from exc
        if not isinstance(value, dict):
            raise ValueError("Rules must be an object")
        return value

    @field_validator("scoring_config")
    @classmethod
    def validate_scoring_config(cls, value: dict) -> dict:
        boosts = value.get("attribute_boosts", {})
        if not isinstance(boosts, dict):
            raise ValueError("attribute_boosts must be a field=value to points mapping")
        for selector, points in boosts.items():
            if not isinstance(selector, str) or "=" not in selector:
                raise ValueError("Record boosts must use field=value keys")
            field_name, target = (part.strip() for part in selector.split("=", 1))
            if field_name.lower() not in {"state", "city", "zip"} or not target:
                raise ValueError("Record boosts support state, city, or zip5 values")
            try:
                score = float(points)
            except (TypeError, ValueError) as exc:
                raise ValueError("Record boost points must be numeric") from exc
            if not math.isfinite(score):
                raise ValueError("Record boost points must be finite")
        return value

    @field_validator("section_key")
    @classmethod
    def valid_section_key(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in RULESET_SECTIONS:
            raise ValueError("section_key must be VALIDATION, HYGIENE, MATCHING, SCORING, or TOLERANCE")
        return normalized

    @field_validator("tolerance_rules")
    @classmethod
    def unique_tolerance_rules(cls, values: list[RulesetTolerancePayload]) -> list[RulesetTolerancePayload]:
        keys = [(item.step_name, item.metric_name) for item in values]
        if len(keys) != len(set(keys)):
            raise ValueError("Each step and metric can have only one threshold rule")
        return values


class SuppressionDecision(BaseModel):
    decision: str
    comment: str = Field(min_length=1, max_length=1000)

    @field_validator("decision")
    @classmethod
    def valid_decision(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in {"APPROVE", "REJECT"}:
            raise ValueError("Decision must be APPROVE or REJECT")
        return value


class SuppressionDatabaseSourcePayload(BaseModel):
    source_reference_version_id: int = Field(gt=0)
    dataset_name: str = Field(min_length=1, max_length=120)
    product_code: str | None = None


class SuppressionRulePayload(BaseModel):
    product_code: str = Field(min_length=1, max_length=64)
    excluded_states: list[str] = Field(default_factory=list)
    contact_frequency_days: int = Field(default=30, ge=0, le=3650)

    @field_validator("product_code")
    @classmethod
    def normalize_product_code(cls, value: str) -> str:
        value = value.strip().upper()
        if not value:
            raise ValueError("product_code cannot be blank")
        return value

    @field_validator("excluded_states")
    @classmethod
    def normalize_states(cls, values: list[str]) -> list[str]:
        normalized = [value.strip().upper() for value in values if value.strip()]
        if any(len(value) != 2 for value in normalized):
            raise ValueError("excluded_states must contain two-letter state codes")
        return list(dict.fromkeys(normalized))


def _serialize_ruleset(item: RulesetVersion, db: Session | None = None) -> dict:
    return {
        "id": item.id,
        "version_number": item.version_number,
        "section_key": item.section_key or "ALL",
        "partner_id": item.partner_id,
        "partner_name": item.partner.name if item.partner else None,
        "display_name": f"{item.partner.name} v{item.version_number}" if item.partner else f"Global v{item.version_number}",
        "status": item.status,
        "is_active": item.is_active,
        "effective_from": item.effective_from.isoformat() if item.effective_from else None,
        "effective_to": item.effective_to.isoformat() if item.effective_to else None,
        "published_at": item.published_at.isoformat() if item.published_at else None,
        "created_by": item.created_by,
        "approved_by": item.approved_by,
        "validation_rules": item.validation_rules_json,
        "hygiene_rules": item.hygiene_rules_json,
        "match_key_config": item.match_key_config_json,
        "scoring_config": item.scoring_config_json,
        "tolerance_rules": [
            {"partner_id": rule.partner_id, "step_name": rule.step_name, "metric_name": rule.metric_name, "warn_threshold_pct": rule.warn_threshold_pct, "stop_threshold_pct": rule.stop_threshold_pct}
            for rule in db.query(ToleranceRule).filter_by(ruleset_version_id=item.id).order_by(ToleranceRule.step_name, ToleranceRule.id).all()
        ] if db else [],
    }


def _serialize_reference(item: ReferenceVersion) -> dict:
    return {
        "id": item.id,
        "ref_type": item.ref_type,
        "partner_id": item.partner_id,
        "product_code": item.product_code,
        "dataset_name": item.dataset_name,
        "version_number": item.version_number,
        "original_file_name": item.original_file_name,
        "storage_uri": item.storage_uri,
        "checksum_sha256": item.checksum_sha256,
        "record_count": item.record_count,
        "status": item.status,
        "is_active": item.is_active,
        "validation_errors": item.validation_errors_json or [],
        "effective_from": item.effective_from.isoformat() if item.effective_from else None,
        "published_at": item.published_at.isoformat() if item.published_at else None,
        "uploaded_by": item.uploaded_by,
        "published_by": item.published_by,
    }


def _read_reference(data: bytes, filename: str) -> pl.DataFrame:
    extension = PurePath(filename).suffix.lower()
    if extension == ".csv":
        return pl.read_csv(io.BytesIO(data), infer_schema_length=100)
    if extension == ".parquet":
        return pl.read_parquet(io.BytesIO(data))
    if extension in {".xlsx", ".xls"}:
        import openpyxl

        workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheet = workbook.active
        rows = list(sheet.values)
        if not rows:
            return pl.DataFrame()
        return pl.DataFrame(rows[1:], schema=[str(value) for value in rows[0]])
    raise ValueError("Only CSV, Parquet, or XLSX reference files are supported")


def _validate_reference(ref_type: str, data: bytes, filename: str) -> tuple[int, list[str]]:
    errors: list[str] = []
    try:
        frame = _read_reference(data, filename)
        columns = set(frame.columns)
        missing = sorted(REFERENCE_REQUIREMENTS[ref_type] - columns)
        if missing:
            errors.append(f"Missing required columns: {', '.join(missing)}")
        if frame.height == 0:
            errors.append("Reference file is empty")
        if "state" in columns:
            invalid_states = frame.filter(~pl.col("state").cast(pl.Utf8).str.len_chars().is_between(2, 2)).height
            if invalid_states:
                errors.append(f"{invalid_states} rows have invalid state values")
    except Exception as exc:
        errors.append(f"Unable to read reference file: {type(exc).__name__}: {exc}")
        frame = None
    return (frame.height if frame is not None else 0), errors


def _normalise(value: object) -> str:
    return " ".join(str(value or "").upper().strip().split())


def _match_key(row: dict) -> str:
    return "|".join(_normalise(row.get(field)) for field in ("first_name", "last_name", "address_std", "zip5"))


def _persist_exclusion_rows(db: Session, ref_type: str, reference_version_id: int, data: bytes, filename: str, partner_id: int | None = None) -> None:
    frame = _read_reference(data, filename)
    rows = frame.to_dicts()
    if ref_type == "SUPPRESSION":
        # Legacy combined bundles remain readable for historical metadata, but
        # new uploads must use one named dataset per reference table.
        return
    for row in rows:
        if ref_type == "POLICYHOLDERS":
            db.add(Policyholder(reference_version_id=reference_version_id, policy_number=row.get("policy_number"), partner_customer_id=row.get("partner_customer_id"), first_name=row.get("first_name"), last_name=row.get("last_name"), address_std=row.get("address_std"), zip5=str(row.get("zip5") or ""), match_key=_match_key(row), is_active=False))
        elif ref_type == "DECEASED":
            db.add(DeceasedRecord(reference_version_id=reference_version_id, first_name=row.get("first_name"), last_name=row.get("last_name"), address_std=row.get("address_std"), zip5=str(row.get("zip5") or ""), date_of_death=row.get("date_of_death"), match_key=_match_key(row), is_active=False))
        elif ref_type == "INACTIVE_BANK_CUSTOMERS":
            db.add(InactiveBankCustomer(reference_version_id=reference_version_id, customer_id=row.get("customer_id"), first_name=row.get("first_name"), last_name=row.get("last_name"), address_std=row.get("address_std"), zip5=str(row.get("zip5") or ""), customer_status=row.get("customer_status") or "INACTIVE", inactive_date=row.get("inactive_date"), match_key=_match_key(row), is_active=False))
        elif ref_type == "DO_NOT_MAIL":
            db.add(DoNotMailRecord(reference_version_id=reference_version_id, first_name=row.get("first_name"), last_name=row.get("last_name"), address_std=row.get("address_std"), zip5=str(row.get("zip5") or ""), requested_date=row.get("requested_date"), match_key=_match_key(row), is_active=False))
        elif ref_type == "PRIOR_RESPONDERS":
            db.add(PriorResponder(reference_version_id=reference_version_id, first_name=row.get("first_name"), last_name=row.get("last_name"), address_std=row.get("address_std"), zip5=str(row.get("zip5") or ""), campaign_id=row.get("campaign_id"), response_date=row.get("response_date"), match_key=_match_key(row), is_active=False))
        elif ref_type == "CLIENT_SUPPRESSION":
            db.add(ClientSuppressionRecord(reference_version_id=reference_version_id, partner_id=partner_id, first_name=row.get("first_name"), last_name=row.get("last_name"), address_std=row.get("address_std"), zip5=str(row.get("zip5") or ""), added_date=row.get("added_date"), match_key=_match_key(row), is_active=False))


def _set_exclusion_rows_active(db: Session, ref_type: str, reference_version_id: int, active: bool) -> None:
    model = EXCLUSION_MODELS.get(ref_type)
    if model:
        db.query(model).filter(model.reference_version_id == reference_version_id).update({"is_active": active}, synchronize_session=False)


@router.get("/reference-data")
def list_reference_versions(
    current_user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> list[dict]:
    versions = db.query(ReferenceVersion).order_by(ReferenceVersion.ref_type, ReferenceVersion.version_number.desc()).all()
    if current_user.role != "ADMIN":
        allowed_partners = get_accessible_partner_ids(current_user)
        if allowed_partners is not None:
            versions = [item for item in versions if item.ref_type not in {"CLIENT_SUPPRESSION", "CASS", "NCOA"} or item.partner_id is None or item.partner_id in allowed_partners]
    serialized = [_serialize_reference(item) for item in versions]
    for item, payload in zip(versions, serialized):
        if item.ref_type == "CLIENT_SUPPRESSION":
            payload["partner_id"] = client_suppression_owner(db, item)
    return serialized


@router.get("/suppression-products")
def list_suppression_products(
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> list[str]:
    query = db.query(Campaign.product_code).distinct()
    allowed = get_accessible_partner_ids(user)
    if allowed is not None:
        query = query.filter(Campaign.partner_id.in_(allowed)) if allowed else query.filter(Campaign.id == -1)
    return sorted({code.strip().upper() for (code,) in query.all() if code and code.strip()})


@router.post("/reference-data/{ref_type}/upload", status_code=status.HTTP_201_CREATED)
async def upload_reference_data(
    ref_type: str,
    file: UploadFile = File(...),
    effective_from: str | None = Form(default=None),
    product_code: str | None = Form(default=None),
    dataset_name: str | None = Form(default=None),
    partner_id: int | None = Form(default=None),
    current_user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    ref_type = ref_type.upper()
    if ref_type not in REFERENCE_REQUIREMENTS:
        raise HTTPException(status_code=400, detail=f"Unsupported reference type: {ref_type}")
    if ref_type == "INACTIVE_BANK_CUSTOMERS":
        raise HTTPException(status_code=400, detail="Inactive bank customer lists are no longer used for new runs")
    if ref_type in {"CLIENT_SUPPRESSION", "CASS", "NCOA"} and partner_id is not None:
        if not partner_id or not db.query(Partner.id).filter(Partner.id == partner_id).first():
            raise HTTPException(status_code=400, detail="Select a valid partner for this reference data")
        allowed_partners = get_accessible_partner_ids(current_user)
        if allowed_partners is not None and partner_id not in allowed_partners:
            raise HTTPException(status_code=403, detail="You do not have access to this partner's suppression lists")
        if ref_type == "CLIENT_SUPPRESSION" and product_code:
            raise HTTPException(status_code=400, detail="Client suppression lists are scoped to a partner, not a product")
    if current_user.role == "DATA_OPS" and ref_type in {"CASS", "NCOA"} and partner_id is None:
        raise HTTPException(status_code=400, detail="Choose a partner to upload partner-scoped postal reference data")
    if current_user.role == "DATA_OPS" and ref_type not in EXCLUSION_TYPES | {"CASS", "NCOA"}:
        raise HTTPException(status_code=403, detail="This reference data is managed by Admin")
    product_code = _validated_product_code(db, product_code)
    if ref_type in GLOBAL_SAFEGUARD_TYPES and product_code is not None:
        raise HTTPException(status_code=400, detail="Deceased and do-not-mail datasets must be global")
    if product_code:
        if ref_type not in PRODUCT_SCOPED_TYPES:
            raise HTTPException(status_code=400, detail="This reference type cannot be product-scoped")
        if current_user.role == "DATA_OPS":
            _scoped_product_partner(db, current_user, product_code)
    if ref_type in GLOBAL_SAFEGUARD_TYPES:
        dataset_name = "GLOBAL"
    elif ref_type in EXCLUSION_TYPES:
        proposed_name = dataset_name if dataset_name and dataset_name.strip() else re.sub(r"[^A-Za-z0-9 _.-]", " ", PurePath(file.filename or "suppression-list.csv").stem)
        dataset_name = _normalized_dataset_name(proposed_name)
    else:
        if dataset_name:
            raise HTTPException(status_code=400, detail="List names are supported only for suppression datasets")
        dataset_name = None
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Reference file is empty")

    current_query = db.query(ReferenceVersion).filter(ReferenceVersion.ref_type == ref_type)
    if ref_type in {"CASS", "NCOA"}:
        current_query = current_query.filter(ReferenceVersion.partner_id == partner_id)
    if ref_type == "CLIENT_SUPPRESSION":
        current_query = current_query.filter(ReferenceVersion.partner_id == partner_id, ReferenceVersion.dataset_name == dataset_name)
    current = current_query.order_by(ReferenceVersion.version_number.desc()).first()
    version = (current.version_number + 1) if current else 1
    record_count, errors = _validate_reference(ref_type, data, file.filename or "reference.csv")
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", file.filename or f"{ref_type.lower()}.csv")
    object_key = f"reference/{ref_type.lower()}/v{version}_{safe_name}"
    if ref_type == "CLIENT_SUPPRESSION":
        object_key = f"partners/{partner_id}/{object_key}"
    storage_uri = storage_client.put_bytes(object_key, data)
    try:
        effective = datetime.fromisoformat(effective_from) if effective_from else datetime.now(timezone.utc)
    except ValueError:
        raise HTTPException(status_code=400, detail="effective_from must be an ISO datetime")

    item = ReferenceVersion(
        ref_type=ref_type,
        partner_id=partner_id if ref_type in {"CLIENT_SUPPRESSION", "CASS", "NCOA"} else None,
        product_code=product_code,
        dataset_name=dataset_name,
        version_number=version,
        storage_uri=storage_uri,
        checksum_sha256=storage_client.sha256_bytes(data),
        record_count=record_count,
        original_file_name=file.filename,
        status="VALIDATED" if not errors else "INVALID",
        validation_errors_json=errors,
        uploaded_by=current_user.id,
        effective_from=effective,
        is_active=False,
    )
    db.add(item)
    db.flush()
    if not errors and ref_type in EXCLUSION_TYPES:
        _persist_exclusion_rows(db, ref_type, item.id, data, file.filename or "reference.csv", partner_id)
    log_audit(db, user_id=current_user.id, action="REFERENCE_DATA_UPLOADED", entity_type="REFERENCE_VERSION", entity_id=item.id, new_value={"ref_type": ref_type, "product_code": product_code, "dataset_name": dataset_name, "version": version, "status": item.status, "record_count": record_count})
    approval_request_id: int | None = None
    if ref_type in EXCLUSION_TYPES and not errors:
        request = ApprovalRequest(
            entity_type="SUPPRESSION_LIST",
            entity_id=str(item.id),
            payload_json={"reference_version_id": item.id, "ref_type": ref_type, "product_code": product_code, "partner_id": partner_id, "dataset_name": dataset_name, "version": version, "maker_role": current_user.role},
            status="PENDING",
            maker_id=current_user.id,
        )
        db.add(request)
        db.flush()
        approval_request_id = request.id
        log_audit(db, user_id=current_user.id, action="SUPPRESSION_UPLOAD_SUBMITTED", entity_type="APPROVAL_REQUEST", entity_id=request.id, new_value={"reference_version_id": item.id, "ref_type": ref_type})
    db.commit()
    result = _serialize_reference(item)
    if ref_type in EXCLUSION_TYPES and not errors:
        result["approval_status"] = "PENDING"
        result["approval_request_id"] = approval_request_id
    return result


@router.post("/suppression-lists/from-database", status_code=status.HTTP_201_CREATED)
def create_suppression_list_from_database(
    payload: SuppressionDatabaseSourcePayload,
    current_user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    """Create an immutable named draft from existing approved database rows."""
    source = db.query(ReferenceVersion).filter(
        ReferenceVersion.id == payload.source_reference_version_id,
        ReferenceVersion.status == "PUBLISHED",
        ReferenceVersion.is_active.is_(True),
        ReferenceVersion.ref_type.in_(NEW_RUN_SUPPRESSION_TYPES),
    ).first()
    if source is None:
        raise HTTPException(status_code=400, detail="Select an active approved database suppression source")
    product_code = _validated_product_code(db, payload.product_code)
    if product_code and current_user.role == "DATA_OPS":
        _scoped_product_partner(db, current_user, product_code)
    if source.ref_type in GLOBAL_SAFEGUARD_TYPES and product_code is not None:
        raise HTTPException(status_code=400, detail="Deceased and do-not-mail datasets must be global")
    if source.product_code is not None and source.product_code != product_code:
        raise HTTPException(status_code=400, detail="Source list is scoped to a different product")
    dataset_name = "GLOBAL" if source.ref_type in GLOBAL_SAFEGUARD_TYPES else _normalized_dataset_name(payload.dataset_name)
    model = EXCLUSION_MODELS[source.ref_type]
    if not db.query(model.id).filter(model.reference_version_id == source.id, model.is_active.is_(True)).first():
        raise HTTPException(status_code=400, detail="Source list has no active database rows")

    latest = db.query(ReferenceVersion).filter(ReferenceVersion.ref_type == source.ref_type).order_by(ReferenceVersion.version_number.desc()).first()
    version_number = latest.version_number + 1 if latest else 1
    item = ReferenceVersion(
        ref_type=source.ref_type,
        product_code=product_code,
        dataset_name=dataset_name,
        version_number=version_number,
        storage_uri=f"database://suppression-source/{source.id}",
        checksum_sha256=source.checksum_sha256,
        record_count=0,
        status="VALIDATED",
        validation_errors_json=[],
        uploaded_by=current_user.id,
        is_active=False,
    )
    db.add(item)
    db.flush()
    copied = 0
    last_id = 0
    while True:
        rows = db.query(model).filter(
            model.reference_version_id == source.id,
            model.is_active.is_(True),
            model.id > last_id,
        ).order_by(model.id).limit(1000).all()
        if not rows:
            break
        for row in rows:
            values = {
                column.name: getattr(row, column.name)
                for column in model.__table__.columns
                if column.name not in {"id", "reference_version_id", "is_active"}
            }
            db.add(model(reference_version_id=item.id, is_active=False, **values))
        last_id = rows[-1].id
        copied += len(rows)
        db.flush()
    item.record_count = copied
    request = ApprovalRequest(
        entity_type="SUPPRESSION_LIST",
        entity_id=str(item.id),
        payload_json={"reference_version_id": item.id, "source_reference_version_id": source.id, "ref_type": item.ref_type, "product_code": product_code, "dataset_name": dataset_name, "version": version_number, "maker_role": current_user.role},
        status="PENDING",
        maker_id=current_user.id,
    )
    db.add(request)
    db.flush()
    log_audit(db, user_id=current_user.id, action="SUPPRESSION_DATABASE_LIST_SUBMITTED", entity_type="APPROVAL_REQUEST", entity_id=request.id, new_value={"reference_version_id": item.id, "source_reference_version_id": source.id, "ref_type": item.ref_type, "product_code": product_code, "dataset_name": dataset_name, "record_count": copied})
    db.commit()
    result = _serialize_reference(item)
    result["approval_status"] = "PENDING"
    result["approval_request_id"] = request.id
    return result


def _publish_reference_version(db: Session, item: ReferenceVersion, publisher: User, *, audit_action: str = "REFERENCE_DATA_PUBLISHED") -> None:
    if item.status != "VALIDATED":
        raise HTTPException(status_code=400, detail="Only validated reference versions can be published")
    if item.ref_type in GLOBAL_SAFEGUARD_TYPES and item.product_code is not None:
        raise HTTPException(status_code=400, detail="Deceased and do-not-mail datasets must be global")
    previous_query = db.query(ReferenceVersion).filter(ReferenceVersion.ref_type == item.ref_type, ReferenceVersion.status == "PUBLISHED")
    if item.ref_type not in GLOBAL_SAFEGUARD_TYPES:
        previous_query = previous_query.filter(ReferenceVersion.product_code == item.product_code, ReferenceVersion.dataset_name == item.dataset_name)
    if item.ref_type in {"CLIENT_SUPPRESSION", "CASS", "NCOA"}:
        previous_query = previous_query.filter(ReferenceVersion.partner_id == item.partner_id)
    previous = previous_query.all()
    for version in previous:
        version.status = "RETIRED"
        version.is_active = False
        _set_exclusion_rows_active(db, item.ref_type, version.id, False)
    item.status = "PUBLISHED"
    item.is_active = True
    item.published_by = publisher.id
    item.published_at = datetime.now(timezone.utc)
    _set_exclusion_rows_active(db, item.ref_type, item.id, True)
    log_audit(db, user_id=publisher.id, action=audit_action, entity_type="REFERENCE_VERSION", entity_id=item.id, new_value={"ref_type": item.ref_type, "product_code": item.product_code, "dataset_name": item.dataset_name, "version": item.version_number})


@router.post("/reference-data/{reference_id}/publish")
def publish_reference_data(
    reference_id: int,
    admin: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    item = db.query(ReferenceVersion).filter(ReferenceVersion.id == reference_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Reference version not found")
    if admin.role == "DATA_OPS":
        enforce_partner_scope(admin, item.partner_id)
        if item.ref_type not in {"CASS", "NCOA"} or item.partner_id is None:
            raise HTTPException(status_code=403, detail="Data Operations can publish only partner-scoped postal reference data")
    if item.ref_type in GLOBAL_SAFEGUARD_TYPES:
        raise HTTPException(status_code=409, detail="Global deceased and do-not-mail updates require maker-checker approval")
    if item.ref_type in EXCLUSION_TYPES and item.uploaded_by is not None:
        raise HTTPException(status_code=409, detail="Uploaded suppression data requires approval by another Admin")
    _publish_reference_version(db, item, admin)
    db.commit()
    return _serialize_reference(item)


@router.get("/suppression-requests")
def list_suppression_requests(
    current_user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> list[dict]:
    requests = db.query(ApprovalRequest).filter(ApprovalRequest.entity_type == "SUPPRESSION_LIST").order_by(ApprovalRequest.created_at.desc()).all()
    maker_ids = {request.maker_id for request in requests}
    maker_roles = {user.id: user.role for user in db.query(User).filter(User.id.in_(maker_ids)).all()}
    if current_user.role == "DATA_OPS":
        requests = [
            request for request in requests
            if request.maker_id == current_user.id
            or (_suppression_maker_role(request, maker_roles) == "ADMIN" and _ops_can_review_suppression(db, current_user, request))
        ]
    return [
        {
            "id": request.id,
            "status": request.status,
            "maker_id": request.maker_id,
            "maker_role": _suppression_maker_role(request, maker_roles),
            "checker_id": request.checker_id,
            "comment": request.comment,
            "payload": request.payload_json,
            "created_at": request.created_at.isoformat(),
            "decided_at": request.decided_at.isoformat() if request.decided_at else None,
        }
        for request in requests
    ]


def _suppression_maker_role(request: ApprovalRequest, maker_roles: dict[int, str]) -> str | None:
    return (request.payload_json or {}).get("maker_role") or maker_roles.get(request.maker_id)


def _ops_can_review_suppression(db: Session, user: User, request: ApprovalRequest) -> bool:
    allowed_partners = get_accessible_partner_ids(user)
    if allowed_partners is None:
        return True
    payload = request.payload_json or {}
    if payload.get("ref_type") == "CLIENT_SUPPRESSION":
        return payload.get("partner_id") in allowed_partners
    product_code = payload.get("product_code")
    if not product_code:
        return False
    partner_ids = {partner_id for (partner_id,) in db.query(Campaign.partner_id).filter(func.upper(func.trim(Campaign.product_code)) == product_code).distinct().all()}
    return bool(partner_ids) and partner_ids.issubset(set(allowed_partners))


@router.post("/suppression-requests/{request_id}/decide")
def decide_suppression_request(
    request_id: int,
    payload: SuppressionDecision,
    reviewer: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    request = db.query(ApprovalRequest).filter(ApprovalRequest.id == request_id, ApprovalRequest.entity_type == "SUPPRESSION_LIST").first()
    if not request:
        raise HTTPException(status_code=404, detail="Suppression approval request not found")
    if request.status != "PENDING":
        raise HTTPException(status_code=400, detail="Suppression approval request is already decided")
    if request.maker_id == reviewer.id:
        raise HTTPException(status_code=403, detail="Maker cannot decide their own suppression list")
    maker = db.query(User).filter(User.id == request.maker_id).first()
    maker_role = _suppression_maker_role(request, {maker.id: maker.role} if maker else {})
    required_role = {"ADMIN": "DATA_OPS", "DATA_OPS": "ADMIN"}.get(maker_role)
    if reviewer.role != required_role:
        raise HTTPException(status_code=403, detail="Suppression list requires review by the opposite authorized role")
    if reviewer.role == "DATA_OPS" and not _ops_can_review_suppression(db, reviewer, request):
        raise HTTPException(status_code=403, detail="Operations reviewer lacks access to this list's partner scope")
    reference_id = int((request.payload_json or {}).get("reference_version_id", request.entity_id))
    item = db.query(ReferenceVersion).filter(ReferenceVersion.id == reference_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Suppression reference version not found")
    request.status = "APPROVED" if payload.decision == "APPROVE" else "REJECTED"
    request.checker_id = reviewer.id
    request.comment = payload.comment
    request.decided_at = datetime.now(timezone.utc)
    if payload.decision == "APPROVE":
        _publish_reference_version(db, item, reviewer, audit_action="SUPPRESSION_LIST_APPROVED")
    else:
        item.status = "RETIRED"
        item.is_active = False
    log_audit(db, user_id=reviewer.id, action="SUPPRESSION_REQUEST_DECIDED", entity_type="APPROVAL_REQUEST", entity_id=request.id, new_value={"decision": request.status, "comment": payload.comment, "reference_version_id": item.id, "maker_id": request.maker_id, "maker_role": maker_role, "reviewer_role": reviewer.role})
    db.commit()
    return {"id": request.id, "status": request.status, "checker_id": request.checker_id, "comment": request.comment}


def _active_ruleset(db: Session, partner_id: int | None = None) -> RulesetVersion | None:
    return published_ruleset_for(db, partner_id=partner_id)


def _clone_ruleset(
    db: Session,
    source: RulesetVersion,
    admin: User,
    *,
    partner_id: int | None = None,
    replace_product_code: str | None = None,
    replacement: SuppressionRulePayload | None = None,
) -> RulesetVersion:
    latest = db.query(RulesetVersion).order_by(RulesetVersion.version_number.desc()).first()
    ruleset = RulesetVersion(
        version_number=(latest.version_number + 1) if latest else 1,
        partner_id=source.partner_id if partner_id is None else partner_id,
        section_key=source.section_key or "ALL",
        effective_from=datetime.now(timezone.utc),
        validation_rules_json=dict(source.validation_rules_json or {}),
        hygiene_rules_json=dict(source.hygiene_rules_json or {}),
        match_key_config_json=dict(source.match_key_config_json or {}),
        scoring_config_json=dict(source.scoring_config_json or {}),
        status="PUBLISHED",
        is_active=True,
        created_by=admin.id,
        approved_by=admin.id,
        published_at=datetime.now(timezone.utc),
    )
    db.add(ruleset)
    db.flush()
    for old_rule in db.query(SuppressionRule).filter(SuppressionRule.ruleset_version_id == source.id).all():
        if replace_product_code == old_rule.product_code and replacement is not None:
            continue
        db.add(SuppressionRule(
            ruleset_version_id=ruleset.id,
            product_code=old_rule.product_code,
            excluded_states_json=list(old_rule.excluded_states_json or []),
            contact_frequency_days=old_rule.contact_frequency_days,
        ))
    if replacement is not None:
        _add_suppression_rule(db, ruleset, replacement)
    elif replace_product_code is None:
        pass
    for tolerance in db.query(ToleranceRule).filter(ToleranceRule.ruleset_version_id == source.id).all():
        db.add(ToleranceRule(
            ruleset_version_id=ruleset.id,
            partner_id=tolerance.partner_id,
            step_name=tolerance.step_name,
            metric_name=tolerance.metric_name,
            warn_threshold_pct=tolerance.warn_threshold_pct,
            stop_threshold_pct=tolerance.stop_threshold_pct,
        ))
    db.flush()
    return ruleset


def _add_suppression_rule(db: Session, ruleset: RulesetVersion, payload: SuppressionRulePayload) -> SuppressionRule:
    rule = SuppressionRule(
        ruleset_version_id=ruleset.id,
        product_code=payload.product_code,
        excluded_states_json=payload.excluded_states,
        contact_frequency_days=payload.contact_frequency_days,
    )
    db.add(rule)
    return rule


def _scoped_product_partner(db: Session, user: User, product_code: str) -> int | None:
    if user.role != "DATA_OPS":
        return None
    allowed = get_accessible_partner_ids(user) or []
    partner_ids = [row[0] for row in db.query(Campaign.partner_id).filter(func.upper(func.trim(Campaign.product_code)) == product_code.upper()).distinct().all()]
    partner_id = next((value for value in partner_ids if value in allowed), None)
    if partner_id is None:
        raise HTTPException(status_code=403, detail="This product is outside your assigned partner scope")
    return partner_id


@router.get("/suppression-rules")
def list_suppression_rules(
    user: User = Depends(require_roles("ADMIN", "DATA_OPS", "ANALYST", "READ_ONLY")),
    db: Session = Depends(get_db),
) -> list[dict]:
    query = db.query(SuppressionRule).join(RulesetVersion, SuppressionRule.ruleset_version_id == RulesetVersion.id)
    allowed = get_accessible_partner_ids(user)
    if allowed is not None:
        query = query.filter(RulesetVersion.partner_id.in_(allowed)) if allowed else query.filter(RulesetVersion.id == -1)
    rules = query.order_by(SuppressionRule.product_code, SuppressionRule.id).all()
    return [
        {
            "id": rule.id,
            "ruleset_version_id": rule.ruleset_version_id,
            "product_code": rule.product_code,
            "excluded_states": rule.excluded_states_json or [],
            "contact_frequency_days": rule.contact_frequency_days,
        }
        for rule in rules
    ]


@router.post("/suppression-rules", status_code=status.HTTP_201_CREATED)
def create_suppression_rule(
    payload: SuppressionRulePayload,
    admin: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    partner_id = _scoped_product_partner(db, admin, payload.product_code)
    source = _active_ruleset(db, partner_id)
    if not source:
        raise HTTPException(status_code=409, detail="No published ruleset is available")
    if db.query(SuppressionRule).filter(SuppressionRule.ruleset_version_id == source.id, SuppressionRule.product_code == payload.product_code).first():
        raise HTTPException(status_code=409, detail="A suppression rule already exists for this product and ruleset")
    ruleset = _clone_ruleset(db, source, admin, partner_id=partner_id)
    rule = _add_suppression_rule(db, ruleset, payload)
    db.flush()
    log_audit(db, user_id=admin.id, action="SUPPRESSION_RULE_CREATED", entity_type="SUPPRESSION_RULE", entity_id=rule.id, new_value={"ruleset_version_id": ruleset.id, "product_code": rule.product_code, "excluded_states": rule.excluded_states_json, "contact_frequency_days": rule.contact_frequency_days})
    db.commit()
    return {"id": rule.id, "ruleset_version_id": rule.ruleset_version_id, "product_code": rule.product_code, "excluded_states": rule.excluded_states_json, "contact_frequency_days": rule.contact_frequency_days}


@router.put("/suppression-rules/{rule_id}")
def update_suppression_rule(
    rule_id: int,
    payload: SuppressionRulePayload,
    admin: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    requested_rule = db.query(SuppressionRule).filter(SuppressionRule.id == rule_id).first()
    if not requested_rule:
        raise HTTPException(status_code=404, detail="Suppression rule not found")
    partner_id = _scoped_product_partner(db, admin, requested_rule.product_code)
    _scoped_product_partner(db, admin, payload.product_code)
    source = _active_ruleset(db, partner_id)
    if not source:
        raise HTTPException(status_code=409, detail="No published ruleset is available")
    current_rule = db.query(SuppressionRule).filter(SuppressionRule.ruleset_version_id == source.id, SuppressionRule.product_code == requested_rule.product_code).first()
    if not current_rule:
        raise HTTPException(status_code=404, detail="Active suppression rule not found")
    old_value = {"ruleset_version_id": source.id, "product_code": current_rule.product_code, "excluded_states": current_rule.excluded_states_json or [], "contact_frequency_days": current_rule.contact_frequency_days}
    duplicate = db.query(SuppressionRule).filter(SuppressionRule.ruleset_version_id == source.id, SuppressionRule.product_code == payload.product_code, SuppressionRule.id != current_rule.id).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="A suppression rule already exists for this product and ruleset")
    ruleset = _clone_ruleset(db, source, admin, partner_id=partner_id, replace_product_code=current_rule.product_code, replacement=payload)
    rule = db.query(SuppressionRule).filter(SuppressionRule.ruleset_version_id == ruleset.id, SuppressionRule.product_code == payload.product_code).first()
    db.flush()
    log_audit(db, user_id=admin.id, action="SUPPRESSION_RULE_UPDATED", entity_type="SUPPRESSION_RULE", entity_id=rule.id, old_value=old_value, new_value={"ruleset_version_id": ruleset.id, "product_code": rule.product_code, "excluded_states": rule.excluded_states_json, "contact_frequency_days": rule.contact_frequency_days})
    db.commit()
    return {"id": rule.id, "ruleset_version_id": rule.ruleset_version_id, "product_code": rule.product_code, "excluded_states": rule.excluded_states_json, "contact_frequency_days": rule.contact_frequency_days}


@router.get("/rulesets")
def list_rulesets(
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
    section_key: str | None = None,
) -> list[dict]:
    query = db.query(RulesetVersion)
    allowed = get_accessible_partner_ids(user)
    if allowed is not None:
        query = query.filter((RulesetVersion.partner_id.is_(None)) | (RulesetVersion.partner_id.in_(allowed)))
    if section_key:
        normalized = section_key.strip().upper()
        if normalized not in RULESET_SECTIONS - {"ALL"}:
            raise HTTPException(status_code=400, detail="Unknown ruleset section")
        query = query.filter(RulesetVersion.section_key.in_((normalized, "ALL")))
    return [_serialize_ruleset(item, db) for item in query.order_by(RulesetVersion.version_number.desc()).all()]


@router.post("/rulesets", status_code=status.HTTP_201_CREATED)
def create_ruleset(
    payload: RulesetPayload,
    maker: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    if maker.role == "DATA_OPS" and payload.partner_id is None:
        raise HTTPException(status_code=400, detail="Choose one of your assigned partners for this ruleset")
    latest = db.query(RulesetVersion).order_by(RulesetVersion.version_number.desc()).first()
    if payload.partner_id is not None:
        partner = db.query(Partner).filter(Partner.id == payload.partner_id).first()
        if not partner:
            raise HTTPException(status_code=404, detail="Partner not found")
        allowed = get_accessible_partner_ids(maker)
        if allowed is not None and payload.partner_id not in allowed:
            raise HTTPException(status_code=403, detail="Access denied for this partner's rulesets")
    item = RulesetVersion(
        version_number=(latest.version_number + 1) if latest else 1,
        partner_id=payload.partner_id,
        section_key=payload.section_key,
        effective_from=payload.effective_from or datetime.now(timezone.utc),
        effective_to=payload.effective_to,
        validation_rules_json=payload.validation_rules,
        hygiene_rules_json=payload.hygiene_rules,
        match_key_config_json=payload.match_key_config,
        scoring_config_json=payload.scoring_config,
        status="DRAFT",
        is_active=False,
        created_by=maker.id,
    )
    db.add(item)
    db.flush()
    if payload.section_key == "TOLERANCE":
        for threshold in payload.tolerance_rules:
            db.add(ToleranceRule(
                ruleset_version_id=item.id, partner_id=payload.partner_id,
                step_name=threshold.step_name, metric_name=threshold.metric_name,
                warn_threshold_pct=threshold.warn_threshold_pct, stop_threshold_pct=threshold.stop_threshold_pct,
            ))
    elif payload.section_key == "ALL":
        # Carry legacy thresholds forward on combined rulesets for compatibility.
        # Older published versions may lack rows, so recover the most recent
        # configured value without modifying any historical ruleset.
        prior_rules = (
            db.query(ToleranceRule)
            .join(RulesetVersion, ToleranceRule.ruleset_version_id == RulesetVersion.id)
            .filter(
                RulesetVersion.version_number < item.version_number,
                RulesetVersion.status.in_(("PUBLISHED", "RETIRED")),
                RulesetVersion.section_key == "ALL",
                or_(RulesetVersion.partner_id == payload.partner_id, RulesetVersion.partner_id.is_(None)),
            )
            .order_by(RulesetVersion.version_number.desc(), ToleranceRule.id.desc())
            .all()
        )
        copied: set[tuple[int | None, str, str]] = set()
        for rule in prior_rules:
            key = (rule.partner_id, rule.step_name, rule.metric_name)
            if key in copied:
                continue
            copied.add(key)
            db.add(ToleranceRule(
                ruleset_version_id=item.id,
                partner_id=rule.partner_id,
                step_name=rule.step_name,
                metric_name=rule.metric_name,
                warn_threshold_pct=rule.warn_threshold_pct,
                stop_threshold_pct=rule.stop_threshold_pct,
            ))
    log_audit(db, user_id=maker.id, action="RULESET_CREATED", entity_type="RULESET_VERSION", entity_id=item.id, new_value={"version": item.version_number, "status": item.status})
    db.commit()
    return _serialize_ruleset(item, db)


@router.put("/rulesets/{ruleset_id}")
def update_ruleset(
    ruleset_id: int,
    payload: RulesetPayload,
    maker: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    item = db.query(RulesetVersion).filter(RulesetVersion.id == ruleset_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Ruleset not found")
    allowed = get_accessible_partner_ids(maker)
    if maker.role == "DATA_OPS" and item.partner_id is None:
        raise HTTPException(status_code=403, detail="Data Operations cannot edit global rulesets")
    if allowed is not None and item.partner_id is not None and item.partner_id not in allowed:
        raise HTTPException(status_code=403, detail="Access denied for this partner's rulesets")
    if item.status != "DRAFT":
        raise HTTPException(status_code=400, detail="Published or retired rulesets cannot be edited")
    if payload.section_key != (item.section_key or "ALL"):
        raise HTTPException(status_code=400, detail="A draft's rule section cannot be changed")
    if item.created_by != maker.id:
        raise HTTPException(status_code=403, detail="Only the draft creator can edit this ruleset")
    if db.query(ApprovalRequest).filter(
        ApprovalRequest.entity_type == "RULESET_PUBLISH",
        ApprovalRequest.entity_id == str(item.id),
        ApprovalRequest.status == "PENDING",
    ).first():
        raise HTTPException(status_code=409, detail="Ruleset cannot be edited while approval is pending")
    item.validation_rules_json = payload.validation_rules
    item.hygiene_rules_json = payload.hygiene_rules
    item.match_key_config_json = payload.match_key_config
    item.scoring_config_json = payload.scoring_config
    if payload.partner_id != item.partner_id:
        raise HTTPException(status_code=400, detail="A draft's partner cannot be changed")
    if item.section_key == "TOLERANCE":
        db.query(ToleranceRule).filter_by(ruleset_version_id=item.id).delete(synchronize_session=False)
        for threshold in payload.tolerance_rules:
            db.add(ToleranceRule(
                ruleset_version_id=item.id, partner_id=item.partner_id,
                step_name=threshold.step_name, metric_name=threshold.metric_name,
                warn_threshold_pct=threshold.warn_threshold_pct, stop_threshold_pct=threshold.stop_threshold_pct,
            ))
    if payload.effective_from is not None:
        item.effective_from = payload.effective_from
    item.effective_to = payload.effective_to
    log_audit(db, user_id=maker.id, action="RULESET_UPDATED", entity_type="RULESET_VERSION", entity_id=item.id, new_value={"version": item.version_number, "status": item.status})
    db.commit()
    return _serialize_ruleset(item, db)


@router.post("/rulesets/{ruleset_id}/publish")
def publish_ruleset(
    ruleset_id: int,
    response: Response,
    maker: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    item = db.query(RulesetVersion).filter(RulesetVersion.id == ruleset_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Ruleset not found")
    allowed = get_accessible_partner_ids(maker)
    if maker.role == "DATA_OPS" and item.partner_id is None:
        raise HTTPException(status_code=403, detail="Data Operations cannot publish global rulesets")
    if allowed is not None and item.partner_id is not None and item.partner_id not in allowed:
        raise HTTPException(status_code=403, detail="Access denied for this partner's rulesets")
    if item.status != "DRAFT":
        raise HTTPException(status_code=400, detail="Only draft rulesets can be published")
    if item.created_by != maker.id:
        raise HTTPException(status_code=403, detail="Only the draft creator can submit this ruleset")
    if maker.role == "DATA_OPS":
        pending = db.query(ApprovalRequest).filter(
            ApprovalRequest.entity_type == "RULESET_PUBLISH",
            ApprovalRequest.entity_id == str(item.id),
            ApprovalRequest.status == "PENDING",
        ).first()
        if pending:
            raise HTTPException(status_code=409, detail="A ruleset approval is already pending")
        request = ApprovalRequest(
            entity_type="RULESET_PUBLISH",
            entity_id=str(item.id),
            payload_json={"ruleset_version_id": item.id, "version": item.version_number},
            status="PENDING",
            maker_id=maker.id,
        )
        db.add(request)
        db.flush()
        log_audit(db, user_id=maker.id, action="RULESET_PUBLISH_SUBMITTED", entity_type="APPROVAL_REQUEST", entity_id=request.id, new_value={"ruleset_version_id": item.id, "version": item.version_number})
        db.commit()
        if response is not None:
            response.status_code = status.HTTP_202_ACCEPTED
        return {"approval_status": "PENDING", "approval_request_id": request.id, **_serialize_ruleset(item, db)}
    item.status = "PUBLISHED"
    item.is_active = True
    item.approved_by = maker.id
    item.published_at = datetime.now(timezone.utc)
    log_audit(db, user_id=maker.id, action="RULESET_PUBLISHED", entity_type="RULESET_VERSION", entity_id=item.id, new_value={"version": item.version_number, "status": item.status})
    db.commit()
    return _serialize_ruleset(item, db)


@router.get("/ruleset-requests")
def list_ruleset_requests(
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> list[dict]:
    query = db.query(ApprovalRequest).filter(ApprovalRequest.entity_type == "RULESET_PUBLISH")
    if user.role == "DATA_OPS":
        query = query.filter(ApprovalRequest.maker_id == user.id)
    requests = query.order_by(ApprovalRequest.created_at.desc()).all()
    return [
        {
            "id": request.id,
            "status": request.status,
            "maker_id": request.maker_id,
            "checker_id": request.checker_id,
            "payload": request.payload_json,
            "comment": request.comment,
            "created_at": request.created_at.isoformat(),
            "decided_at": request.decided_at.isoformat() if request.decided_at else None,
        }
        for request in requests
    ]


@router.post("/ruleset-requests/{request_id}/decide")
def decide_ruleset_request(
    request_id: int,
    payload: SuppressionDecision,
    admin: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    request = db.query(ApprovalRequest).filter(
        ApprovalRequest.id == request_id,
        ApprovalRequest.entity_type == "RULESET_PUBLISH",
    ).first()
    if not request:
        raise HTTPException(status_code=404, detail="Ruleset approval request not found")
    if request.status != "PENDING":
        raise HTTPException(status_code=400, detail="Ruleset approval request is already decided")
    if request.maker_id == admin.id:
        raise HTTPException(status_code=403, detail="Maker cannot approve their own ruleset change")
    ruleset_id = int((request.payload_json or {}).get("ruleset_version_id", request.entity_id))
    item = db.query(RulesetVersion).filter(RulesetVersion.id == ruleset_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Ruleset not found")
    request.status = "APPROVED" if payload.decision == "APPROVE" else "REJECTED"
    request.checker_id = admin.id
    request.comment = payload.comment
    request.decided_at = datetime.now(timezone.utc)
    if payload.decision == "APPROVE":
        if item.status != "DRAFT":
            raise HTTPException(status_code=409, detail="Ruleset is no longer a draft")
        item.status = "PUBLISHED"
        item.is_active = True
        item.approved_by = admin.id
        item.published_at = datetime.now(timezone.utc)
    log_audit(db, user_id=admin.id, action="RULESET_REQUEST_DECIDED", entity_type="APPROVAL_REQUEST", entity_id=request.id, new_value={"decision": request.status, "ruleset_version_id": item.id, "comment": payload.comment}, checker_id=admin.id)
    if payload.decision == "APPROVE":
        log_audit(db, user_id=admin.id, action="RULESET_PUBLISHED", entity_type="RULESET_VERSION", entity_id=item.id, new_value={"version": item.version_number, "status": item.status}, checker_id=admin.id)
    db.commit()
    return {"id": request.id, "status": request.status, "checker_id": request.checker_id, "ruleset": _serialize_ruleset(item, db), "comment": request.comment}
