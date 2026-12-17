"""Run intake APIs for Data Operations users."""

from __future__ import annotations

from datetime import date, datetime, timezone
import io
import json
import re
from collections import defaultdict
from uuid import uuid4

import polars as pl
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from openpyxl import load_workbook
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, get_accessible_partner_ids, mask_pii_record, require_roles
from app.db.models import ApprovalRequest, Campaign, CustomWidgetDefinition, Partner, PartnerLayout, PipelineVersion, PipelineWidget, ProspectRecord, RecordLineage, ReferenceVersion, RulesetVersion, Run, RunStepMetric, User, WidgetRelease
from app.db.session import get_db
from app.services.pipeline_stages import DEFAULT_STEPS, PIPELINE_STAGES
from app.services.pipelines import latest, pin_pipeline, skipped_steps, stage_settings
from app.services.audit import log_audit
from app.services.deduplication import deduplicate_run
from app.services.suppression import suppress_run
from app.services.tolerance import displayed_tolerance_status, evaluate_run_tolerances, metric_rate_pct, serialize_tolerance_result, tolerance_rule_for
from app.services.file_intake import check_file, check_width, policy_for, prospect_filename_error, read_csv, resolve_layout
from app.services.storage import storage_client
from app.services.notifications import notify_run_event
from app.services.report_email import delivery_options, send_pdf
from app.services.run_reports import OUTCOMES, report_bytes
from app.services.rulesets import published_ruleset_for
from app.services.reference_scope import GLOBAL_SAFEGUARD_TYPES, NEW_RUN_SUPPRESSION_TYPES, OPTIONAL_SUPPRESSION_TYPES, pinned_reference_versions, selected_reference_versions
from app.worker.celery_app import process_pipeline

router = APIRouter(prefix="/api/v1/runs", tags=["Pipeline Runs"])

SUPPORTED_EXTENSIONS = {".csv", ".xlsx"}
# These are the fixed standard-schema fields needed to map a file into the
# pipeline. Record-level validation rules remain database-configured in MKT-6.
INTAKE_REQUIRED_STANDARD_FIELDS = ("first_name", "last_name", "address_1", "city", "state", "zip")

REASON_MESSAGES = {
    "VAL_INVALID_ZIP": "The ZIP code is not in a valid 5-digit or ZIP+4 format.",
    "VAL_INVALID_STATE": "The state value is not a recognized two-letter state code.",
    "VAL_JUNK_VALUE": "A required field contains a placeholder or junk value.",
    "VAL_INVALID_DOB": "The date of birth could not be parsed.",
    "VAL_FUTURE_DOB": "The date of birth is in the future.",
    "VAL_AGE_OUT_OF_RANGE": "The calculated age is outside the configured campaign range.",
    "CASS_UNVERIFIED": "Postal reference data could not confirm this address. Review it before mailing.",
    "CASS_CONFIRMED_UNDELIVERABLE": "The postal reference marks this address as undeliverable.",
    "CASS_UNDELIVERABLE": "The standardized address was not found in the simulated CASS/DPV reference data.",
    "CASS_MISSING_UNIT": "The address matched CASS, but the simulated DPV data indicates a missing unit.",
}

def describe_reason(code: str, values: dict[str, object]) -> str:
    if code == "VAL_MISSING_FIELD":
        missing = [
            field
            for field in INTAKE_REQUIRED_STANDARD_FIELDS
            if not str(values.get("zip_code" if field == "zip" else field) or "").strip()
        ]
        fields = ", ".join(f"`{field}`" for field in missing) or "a required field"
        return f"Required field(s) {fields} are empty in this input row. Check the source value or partner layout mapping."
    if ":" in code:
        base, field = code.split(":", 1)
        return f"{REASON_MESSAGES.get(base, base)} Field: `{field}`."
    return REASON_MESSAGES.get(code, code.replace("_", " ").capitalize())


class RunDecision(BaseModel):
    decision: str
    comment: str = Field(min_length=1, max_length=1000)

    @field_validator("decision")
    @classmethod
    def normalize_decision(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in {"APPROVE", "REJECT"}:
            raise ValueError("Decision must be APPROVE or REJECT")
        return value


class ApprovalDecision(BaseModel):
    decision: str
    comment: str = Field(min_length=1, max_length=1000)

    @field_validator("decision")
    @classmethod
    def normalize_decision(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in {"APPROVE", "REJECT"}:
            raise ValueError("Decision must be APPROVE or REJECT")
        return value


def _inspect_file(data: bytes, extension: str, policy=None) -> tuple[list[str], int]:
    """Read only intake structure; detailed record validation belongs to MKT-6."""
    if extension == ".csv":
        if policy:
            columns, rows = read_csv(data, policy)
            return columns, len(rows)
        frame = pl.read_csv(io.BytesIO(data), infer_schema_length=0)
        return frame.columns, frame.height
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    rows = list(workbook.active.values)
    if not rows:
        return [], 0
    headers = [str(value).strip() for value in rows[0] if value is not None and str(value).strip()]
    if policy:
        for index, row in enumerate(rows[1:], 2):
            check_width(len(row), len(rows[0]), index)
    return headers, max(len(rows) - 1, 0)


def _intake_reason(data: bytes, extension: str, layout: PartnerLayout | None, ruleset: RulesetVersion, structure=None) -> str | None:
    if not data:
        return "Uploaded file is empty"
    try:
        columns, row_count = structure if structure is not None else _inspect_file(data, extension)
    except Exception:
        return "File is corrupt or unreadable"
    if not columns or row_count == 0:
        return "Uploaded file is empty"

    required_fields = (ruleset.validation_rules_json or {}).get("required_fields") or INTAKE_REQUIRED_STANDARD_FIELDS
    column_map = layout.column_map_json if layout else {}
    incoming = {column.upper(): column for column in columns}
    missing = []
    for standard_field in required_fields:
        source_field = next((source for source, target in column_map.items() if target == standard_field), standard_field)
        if source_field.upper() not in incoming:
            missing.append(source_field)
    if missing:
        return f"Missing mandatory column: {missing[0]}" if len(missing) == 1 else f"Missing mandatory columns: {', '.join(missing)}"
    return None


def _suggest_layout(columns: list[str]) -> tuple[dict[str, str], list[str]]:
    """Suggest standard fields from common header words; Admin reviews the draft."""
    aliases = {
        "first_name": {"first_name", "firstname", "fname", "first", "given_name", "givenname", "forename"},
        "last_name": {"last_name", "lastname", "lname", "last", "surname", "family_name", "familyname"},
        "address_1": {"address_1", "address1", "address", "street", "street_address", "streetline1"},
        "address_2": {"address_2", "address2", "streetline2", "apt_unit", "unit"},
        "city": {"city", "town", "municipality"},
        "state": {"state", "state_code", "province", "region_code"},
        "zip": {"zip", "zip5", "zipcode", "zip_code", "postal", "postal_code", "postalcode", "postcode"},
        "dob": {"dob", "birth_date", "birthdate", "date_of_birth", "birth_dt"},
        "partner_customer_id": {"partner_customer_id", "customer_id", "cust_id", "member_no", "account_ref"},
        "last_mailed_date": {"last_mailed_date", "last_mailed_dt", "last_contacted"},
    }

    def guess(column: str) -> str | None:
        separated = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])|(?<=[a-z0-9])(?=[A-Z])", "_", column.strip())
        normalized = re.sub(r"[^a-z0-9]+", "_", separated.lower()).strip("_")
        exact = next((standard for standard, candidates in aliases.items() if normalized in candidates), None)
        if exact:
            return exact
        words = set(normalized.split("_"))
        if words & {"given", "forename", "fname"} or "first" in words and "name" in words:
            return "first_name"
        if words & {"family", "surname", "lname"} or "last" in words and "name" in words:
            return "last_name"
        if words & {"address", "street", "residence"}:
            return "address_2" if words & {"2", "second", "unit", "apartment"} else "address_1"
        if words & {"city", "town", "municipality"}:
            return "city"
        if words & {"state", "province", "region"}:
            return "state"
        if words & {"zip", "postal", "postcode"}:
            return "zip"
        if "dob" in words or "birth" in words and words & {"date", "dt"}:
            return "dob"
        if words & {"customer", "member"} and words & {"id", "number", "no", "key", "ref"} or {"record", "key"} <= words:
            return "partner_customer_id"
        if words & {"mailed", "contacted"} and words & {"date", "dt"}:
            return "last_mailed_date"
        return None

    mapping: dict[str, str] = {}
    used_targets: set[str] = set()
    unmapped: list[str] = []
    for column in columns:
        target = guess(column)
        if target and target not in used_targets:
            mapping[column] = target
            used_targets.add(target)
        else:
            unmapped.append(column)
    return mapping, unmapped


def _matching_layouts(db: Session, partner_id: int, extension: str, columns: list[str], ruleset: RulesetVersion | None, user: User | None = None, fixed_layout=None) -> list[PartnerLayout]:
    """Only approved layouts whose source columns cover the configured required fields."""
    required = set((ruleset.validation_rules_json or {}).get("required_fields") or INTAKE_REQUIRED_STANDARD_FIELDS) if ruleset else set(INTAKE_REQUIRED_STANDARD_FIELDS)
    incoming = {column.casefold() for column in columns}
    query = db.query(PartnerLayout).filter(PartnerLayout.file_format == extension[1:].upper())
    if fixed_layout:
        query = query.filter(PartnerLayout.id == fixed_layout.id)
    else:
        from app.db.models import LayoutIntakePolicy
        query = query.filter(PartnerLayout.is_active.is_(True), ~PartnerLayout.id.in_(db.query(LayoutIntakePolicy.layout_id)))
    if user is not None and user.role != "ADMIN":
        query = query.filter(PartnerLayout.partner_id == partner_id)
        allowed = get_accessible_partner_ids(user)
        if allowed is not None:
            query = query.filter(PartnerLayout.partner_id.in_(allowed)) if allowed else query.filter(PartnerLayout.id == -1)
    layouts = query.all()
    matches = [layout for layout in layouts if set(layout.column_map_json.values()) >= required and all(source.casefold() in incoming for source in layout.column_map_json)]
    return sorted(matches, key=lambda layout: (layout.partner_id != partner_id, -layout.version, layout.id))


def intake_context(db, partner_id, pipeline_version_id=None):
    pipeline = latest(db, partner_id, "PUBLISHED") if partner_id and pipeline_version_id is None else None
    if pipeline_version_id is not None:
        pipeline = db.query(PipelineVersion).filter_by(id=pipeline_version_id, partner_id=partner_id, status="PUBLISHED").first()
        if not pipeline:
            raise HTTPException(status_code=400, detail="Select a published pipeline version for this partner.")
    pinned = stage_settings(db, pipeline).get("INTAKE", {}).get("layout_id")
    layout = resolve_layout(db, partner_id, pinned) if partner_id else None
    policy = policy_for(db, layout)
    return pipeline, layout, policy, layout if pinned or policy else None


async def inspect_upload(file, name, extension, layout, policy):
    data = await file.read(policy["max_size_mb"] * 1024 * 1024 + 1) if policy else await file.read()
    try:
        if policy:
            check_file(name, len(data), layout, policy, validate_filename=False)
        structure = _inspect_file(data, extension, policy)
        if policy and not structure[1]:
            raise ValueError("The file has no data rows.")
        return data, structure
    except Exception as exc:
        if policy:
            raise HTTPException(400, str(exc) if isinstance(exc, ValueError) else "File is corrupt or unreadable.") from exc
        return data, ([], 0)


@router.post("/inspect-layout")
async def inspect_partner_file_layout(
    file: UploadFile = File(...),
    partner_id: int | None = Form(default=None),
    layout_id: int | None = Form(default=None),
    pipeline_version_id: int | None = Form(default=None),
    received_date: str | None = Form(default=None),
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    """Preview headers and suggest a layout without creating a run or activating a layout."""
    if partner_id is not None:
        enforce_partner_scope(user, partner_id)
    original_name = file.filename or ""
    if partner_id is not None:
        if not received_date:
            raise HTTPException(status_code=400, detail="received_date is required to validate the filename")
        partner = db.query(Partner).filter(Partner.id == partner_id, Partner.is_active.is_(True)).first()
        if not partner:
            raise HTTPException(status_code=404, detail="Active partner not found")
        try:
            parsed_received_date = date.fromisoformat(received_date)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="received_date must use YYYY-MM-DD format") from exc
        filename_error = prospect_filename_error(original_name, partner, parsed_received_date)
        if filename_error:
            raise HTTPException(status_code=400, detail=filename_error)
    extension = "." + original_name.rsplit(".", 1)[-1].lower() if "." in original_name else ""
    if extension not in SUPPORTED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Only CSV and XLSX files are supported")
    pipeline, active_layout, policy, fixed = intake_context(db, partner_id, pipeline_version_id)
    if layout_id is not None and (not active_layout or layout_id != active_layout.id):
        raise HTTPException(409, "Select the current published pipeline layout for this partner.")
    _, (columns, row_count) = await inspect_upload(file, original_name, extension, active_layout, policy)
    if not columns:
        raise HTTPException(400, "Unable to read the file headers")
    mapping, unmapped = _suggest_layout(columns)
    matches = []
    if partner_id is not None:
        matches = _matching_layouts(db, partner_id, extension, columns, published_ruleset_for(db, partner_id=partner_id), user, fixed)
        if policy and not matches:
            raise HTTPException(400, "File headers do not contain the mapped columns in the published layout.")
    active_matches = bool(active_layout and any(row.id == active_layout.id for row in matches))
    return {"partner_id": partner_id, "file_name": original_name, "file_format": extension[1:].upper(), "columns": columns, "row_count": row_count, "suggested_mapping": mapping, "unmapped_columns": unmapped, "active_layout_matches": active_matches, "active_layout_version": active_layout.version if active_layout else None, "selected_layout_id": matches[0].id if matches else None, "matching_layouts": [{"id": layout.id, "partner_id": layout.partner_id, "display_name": layout.display_name, "version": layout.version, "file_format": layout.file_format, "column_map": layout.column_map_json} for layout in matches]}


def _serialize_run(run: Run) -> dict:
    return {
        "run_id": run.id,
        "partner_id": run.partner_id,
        "campaign_id": run.campaign_id,
        "status": run.status,
        "current_step": run.current_step,
        "raw_file_name": run.raw_file_name,
        "raw_file_uri": run.raw_file_uri,
        "raw_checksum_sha256": run.raw_checksum_sha256,
        "received_date": run.received_date,
        "ruleset_version_id": run.ruleset_version_id,
        "pipeline_version_id": run.pipeline_binding.version_id if run.pipeline_binding else None,
        "layout_version_id": run.layout_version_id,
        "reference_version_ids": run.reference_version_ids or {},
        "intake_rejection_reason": run.intake_rejection_reason,
        "failure_reason": run.failure_reason,
        "data_purged": run.data_purged,
        "purged_at": run.purged_at.isoformat() if run.purged_at else None,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


def _serialize_deduplication(summary) -> dict:
    return {
        "step_name": "DEDUPLICATION",
        "in_count": summary.in_count,
        "passed_count": summary.survivor_count,
        "rejected_count": summary.duplicate_count,
        "duplicate_count": summary.duplicate_count,
        "survivor_count": summary.survivor_count,
    }


def _serialize_run_metric(db: Session, run: Run, metric: RunStepMetric) -> dict:
    rule = tolerance_rule_for(db, run, metric)
    return {
        "id": metric.id,
        "step_name": metric.step_name,
        "metric_name": metric.metric_name,
        "in_count": metric.in_count,
        "passed_count": metric.passed_count,
        "changed_count": metric.changed_count,
        "rejected_count": metric.rejected_count,
        "tolerance_status": displayed_tolerance_status(rule, metric),
        "rate_pct": metric_rate_pct(metric, metric.metric_name),
        "warn_threshold_pct": rule.warn_threshold_pct if rule else None,
        "stop_threshold_pct": rule.stop_threshold_pct if rule else None,
        "reason_breakdown": metric.reason_breakdown_json or {},
        "created_at": metric.created_at.isoformat() if metric.created_at else None,
    }


@router.post("/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_partner_file(
    file: UploadFile = File(...),
    partner_id: int = Form(...),
    campaign_id: int = Form(...),
    product_code: str | None = Form(default=None),
    received_date: str = Form(...),
    layout_id: int | None = Form(default=None),
    suppression_list_ids: str | None = Form(default=None),
    pipeline_version_id: int | None = Form(default=None),
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    """Archive the raw file and create either a queued or rejected intake Run."""
    enforce_partner_scope(user, partner_id)
    partner = db.query(Partner).filter(Partner.id == partner_id, Partner.is_active.is_(True)).first()
    if not partner:
        raise HTTPException(status_code=404, detail="Active partner not found")
    try:
        parsed_received_date = date.fromisoformat(received_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="received_date must use YYYY-MM-DD format") from exc
    filename_error = prospect_filename_error(file.filename or "", partner, parsed_received_date)
    if filename_error:
        raise HTTPException(status_code=400, detail=filename_error)
    campaign = db.query(Campaign).filter(Campaign.id == campaign_id, Campaign.partner_id == partner_id).first()
    if not campaign:
        raise HTTPException(status_code=400, detail="Campaign does not belong to the selected partner")
    selected_product = (product_code or campaign.product_code).strip().upper()
    partner_products = {row[0].strip().upper() for row in db.query(Campaign.product_code).filter_by(partner_id=partner_id)}
    if selected_product not in partner_products:
        raise HTTPException(status_code=400, detail="Product does not belong to the selected partner")

    original_name = file.filename or ""
    extension = "." + original_name.rsplit(".", 1)[-1].lower() if "." in original_name else ""
    if extension not in SUPPORTED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Only CSV and XLSX files are supported")
    pipeline, layout, policy, fixed = intake_context(db, partner_id, pipeline_version_id)
    media_settings = stage_settings(db, pipeline).get("MEDIA_LINK", {})
    if pipeline and "MEDIA_LINK" in pipeline.steps:
        selected_media_campaign_id = media_settings.get("campaign_id")
        legacy_campaign_ids = media_settings.get("campaign_ids")
        if selected_media_campaign_id is None and legacy_campaign_ids is not None:
            if len(legacy_campaign_ids) != 1:
                raise HTTPException(status_code=409, detail="Update the pipeline's Media link stage to select exactly one campaign.")
            selected_media_campaign_id = legacy_campaign_ids[0]
        if selected_media_campaign_id is None:
            raise HTTPException(status_code=409, detail="Select one campaign in the pipeline's Media link stage before starting a run.")
        if campaign.id != selected_media_campaign_id:
            raise HTTPException(status_code=400, detail="Choose the campaign selected in this pipeline's Media link stage.")
    data, (columns, row_count) = await inspect_upload(file, original_name, extension, layout, policy)

    ruleset = published_ruleset_for(db, partner_id=partner_id)
    if not ruleset:
        raise HTTPException(status_code=409, detail="No published Validation ruleset is available for this partner. Publish a Validation ruleset before starting a run.")
    matches = _matching_layouts(db, partner_id, extension, columns, ruleset, user, fixed) if columns and row_count else []
    if policy and not matches:
        raise HTTPException(400, "File headers do not contain the mapped columns in the published layout.")
    required_layout = stage_settings(db, pipeline).get("INTAKE", {}).get("layout_id")
    if required_layout:
        if layout_id is not None and layout_id != required_layout:
            raise HTTPException(409, "The published pipeline requires a different layout.")
        layout_id = required_layout
    if layout_id is not None:
        layout = next((candidate for candidate in matches if candidate.id == layout_id), None)
        if layout is None:
            raise HTTPException(status_code=400, detail="Selected layout is not approved or does not match the file headers")
        if user.role != "ADMIN" and layout.partner_id != partner_id:
            raise HTTPException(status_code=403, detail="Only an Admin can reuse another partner's layout for this run")
    elif matches:
        layout = next((candidate for candidate in matches if candidate.partner_id == partner_id), matches[0] if user.role == "ADMIN" else None)
    if layout is None and columns and row_count:
        raise HTTPException(status_code=409, detail="No approved layout matches this file. Review and activate a layout before uploading")
    rejection_reason = _intake_reason(data, extension, layout, ruleset, (columns, row_count) if columns else None)

    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", original_name)
    run_id = str(uuid4())
    reference_version_ids = pinned_reference_versions(db, selected_product, partner_id)
    available_global = {key.split(":", 1)[0] for key in reference_version_ids if key.split(":", 1)[0] in GLOBAL_SAFEGUARD_TYPES}
    if available_global != GLOBAL_SAFEGUARD_TYPES:
        raise HTTPException(status_code=409, detail="Approved global deceased and do-not-mail datasets are required before creating a run")
    selected_ids: set[int] = set()
    if suppression_list_ids is not None:
        try:
            submitted_ids = json.loads(suppression_list_ids)
        except (TypeError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail="suppression_list_ids must be a JSON array of approved list IDs") from exc
        if not isinstance(submitted_ids, list) or any(type(value) is not int or value <= 0 for value in submitted_ids) or len(submitted_ids) != len(set(submitted_ids)):
            raise HTTPException(status_code=400, detail="suppression_list_ids must contain unique positive list IDs")
        selected_ids = set(submitted_ids)
        selectable = db.query(ReferenceVersion).filter(
            ReferenceVersion.id.in_(reference_version_ids.values()),
            ReferenceVersion.ref_type.in_(OPTIONAL_SUPPRESSION_TYPES),
        ).all()
        if not selected_ids.issubset({version.id for version in selectable}):
            raise HTTPException(status_code=400, detail="Only approved optional lists for this campaign product may be selected")
    reference_version_ids = selected_reference_versions(db, selected_product, selected_ids, partner_id)

    storage_uri = storage_client.put_bytes(f"raw/{partner_id}/{campaign_id}/{run_id}_{safe_name}", data)
    checksum = storage_client.sha256_bytes(data)

    run = Run(
        id=run_id,
        partner_id=partner_id,
        campaign_id=campaign_id,
        product_code=selected_product,
        campaign_target_states_json=campaign.target_states_json or [],
        ruleset_version_id=ruleset.id,
        layout_version_id=layout.id if layout else None,
        reference_version_ids=reference_version_ids,
        status="REJECTED_INTAKE" if rejection_reason else "QUEUED",
        current_step="INTAKE",
        raw_file_name=original_name,
        raw_file_uri=storage_uri,
        raw_checksum_sha256=checksum,
        received_date=parsed_received_date.isoformat(),
        triggered_by=user.id,
        intake_rejection_reason=rejection_reason,
    )
    db.add(run)
    db.flush()
    pin_pipeline(db, run, pipeline)
    log_audit(
        db,
        user_id=user.id,
        action="PARTNER_FILE_REJECTED" if rejection_reason else "PARTNER_FILE_UPLOADED",
        entity_type="RUN",
        entity_id=run.id,
        new_value={"partner_id": partner_id, "campaign_id": campaign_id, "layout_version_id": run.layout_version_id, "file_name": original_name, "checksum_sha256": checksum, "status": run.status, "rejection_reason": rejection_reason, "suppression_reference_version_ids": {key: value for key, value in reference_version_ids.items() if key.split(":", 1)[0] in NEW_RUN_SUPPRESSION_TYPES}},
    )
    db.commit()
    if rejection_reason:
        notify_run_event(db, run, "RUN_REJECTED")
        db.commit()
    if not rejection_reason:
        process_pipeline.delay(run.id)
    return _serialize_run(run)


@router.post("/scan-landings")
def scan_partner_landings(
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    """Run a due landing scan manually for operational verification."""
    from app.services.landing_intake import scan_landings

    return scan_landings(db)


def _s3_landing_prefix(partner: Partner) -> str:
    prefix = (partner.landing_prefix or "").strip().strip("/")
    if prefix.startswith("s3://"):
        _, _, rest = prefix.partition("s3://")
        bucket, _, prefix = rest.partition("/")
        if bucket != storage_client.bucket:
            raise HTTPException(status_code=400, detail="Partner landing path is outside the configured S3 bucket.")
    return prefix.strip("/")


@router.get("/s3-sources")
def list_s3_sources(
    partner_id: int = Query(...),
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> list[dict]:
    enforce_partner_scope(user, partner_id)
    partner = db.query(Partner).filter_by(id=partner_id, is_active=True).first()
    if not partner:
        raise HTTPException(status_code=404, detail="Active partner not found")
    if storage_client.backend != "s3":
        return []
    prefix = _s3_landing_prefix(partner)
    if not prefix:
        return []
    keys = storage_client.list_keys(prefix)
    return [{"key": key, "name": key.rsplit("/", 1)[-1]} for key in keys
            if key.lower().endswith((".csv", ".xlsx"))]


@router.get("/s3-source")
def fetch_s3_source(
    partner_id: int = Query(...),
    key: str = Query(..., min_length=1),
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    enforce_partner_scope(user, partner_id)
    partner = db.query(Partner).filter_by(id=partner_id, is_active=True).first()
    if not partner:
        raise HTTPException(status_code=404, detail="Active partner not found")
    if storage_client.backend != "s3":
        raise HTTPException(status_code=400, detail="S3 input is not enabled for this environment.")
    prefix = _s3_landing_prefix(partner)
    clean_key = key.lstrip("/")
    if not prefix or not clean_key.startswith(prefix + "/") or not clean_key.lower().endswith((".csv", ".xlsx")):
        raise HTTPException(status_code=400, detail="Choose a CSV or XLSX file inside this partner's S3 landing folder.")
    try:
        data = storage_client.get_bytes(clean_key)
    except Exception as exc:
        raise HTTPException(status_code=404, detail="S3 file could not be read.") from exc
    filename = re.sub(r"[^A-Za-z0-9_.-]", "_", clean_key.rsplit("/", 1)[-1])
    return StreamingResponse(iter([data]), media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/{run_id}/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_run(
    run_id: str,
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    run = db.query(Run).filter(Run.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    enforce_partner_scope(user, run.partner_id)
    if run.status != "FAILED":
        raise HTTPException(status_code=409, detail="Only failed runs can be retried")
    run.status = "QUEUED"
    run.failure_reason = None
    db.commit()
    process_pipeline.delay(run.id)
    return {"run_id": run.id, "status": run.status, "current_step": run.current_step, "message": "Run queued from its last incomplete checkpoint"}


@router.post("/{run_id}/deduplicate")
def run_deduplication(
    run_id: str,
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    """Execute the deduplication station for a queued or running campaign run."""
    run = db.query(Run).filter(Run.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    enforce_partner_scope(user, run.partner_id)
    if run.status in {"REJECTED_INTAKE", "REJECTED_BY_USER", "COMPLETED", "NEEDS_REVIEW"}:
        raise HTTPException(status_code=409, detail=f"Run status {run.status} cannot be deduplicated")
    ruleset = db.query(RulesetVersion).filter(RulesetVersion.id == run.ruleset_version_id).first()
    if ruleset is None:
        raise HTTPException(status_code=409, detail="Run ruleset is not available")
    try:
        summary = deduplicate_run(db, run_id=run_id, match_key_config=ruleset.match_key_config_json or {})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    log_audit(
        db,
        user_id=user.id,
        action="PIPELINE_DEDUPLICATION_COMPLETED",
        entity_type="RUN",
        entity_id=run_id,
        new_value={"in_count": summary.in_count, "survivor_count": summary.survivor_count, "duplicate_count": summary.duplicate_count},
    )
    db.commit()
    return {"run_id": run_id, **_serialize_deduplication(summary)}


@router.post("/{run_id}/suppress")
def run_suppression(
    run_id: str,
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    """Execute named suppression datasets for a deduplicated run."""
    run = db.query(Run).filter(Run.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    enforce_partner_scope(user, run.partner_id)
    if run.status in {"REJECTED_INTAKE", "REJECTED_BY_USER", "COMPLETED", "NEEDS_REVIEW"}:
        raise HTTPException(status_code=409, detail=f"Run status {run.status} cannot be suppressed")
    try:
        summary = suppress_run(db, run_id=run_id, partner_id=run.partner_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    log_audit(
        db,
        user_id=user.id,
        action="PIPELINE_SUPPRESSION_COMPLETED",
        entity_type="RUN",
        entity_id=run_id,
        new_value={"in_count": summary.in_count, "passed_count": summary.passed_count, "suppressed_count": summary.suppressed_count, "reason_breakdown": summary.reason_breakdown},
    )
    db.commit()
    return {"run_id": run_id, "step_name": "SUPPRESSION", "in_count": summary.in_count, "passed_count": summary.passed_count, "suppressed_count": summary.suppressed_count, "reason_breakdown": summary.reason_breakdown}


@router.post("/{run_id}/decision", status_code=status.HTTP_201_CREATED)
def submit_run_decision(
    run_id: str,
    payload: RunDecision,
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    run = db.query(Run).filter(Run.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    enforce_partner_scope(user, run.partner_id)
    if run.status != "NEEDS_REVIEW":
        raise HTTPException(status_code=409, detail="Only runs in NEEDS_REVIEW can receive a decision")
    stop_metric = db.query(RunStepMetric).filter(RunStepMetric.run_id == run_id, RunStepMetric.step_name == run.current_step, RunStepMetric.tolerance_status == "STOP").order_by(RunStepMetric.id).first()
    if stop_metric is None:
        raise HTTPException(status_code=409, detail="Run has no recorded stop breach")
    pending = db.query(ApprovalRequest).filter(ApprovalRequest.entity_type == "RUN_OVERRIDE", ApprovalRequest.entity_id == run_id, ApprovalRequest.status == "PENDING").first()
    if pending:
        raise HTTPException(status_code=409, detail="A run decision is already pending Admin approval")
    request = ApprovalRequest(
        entity_type="RUN_OVERRIDE",
        entity_id=run_id,
        payload_json={"requested_decision": payload.decision, "stop_step": stop_metric.step_name, "comment": payload.comment},
        status="PENDING",
        maker_id=user.id,
    )
    db.add(request)
    db.flush()
    log_audit(db, user_id=user.id, action="RUN_DECISION_SUBMITTED", entity_type="APPROVAL_REQUEST", entity_id=request.id, new_value={"run_id": run_id, "requested_decision": payload.decision, "stop_step": stop_metric.step_name})
    db.commit()
    return {"approval_id": request.id, "run_id": run_id, "status": request.status, "requested_decision": payload.decision, "stop_step": stop_metric.step_name}


@router.get("/approvals")
def list_run_approvals(
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> list[dict]:
    query = db.query(ApprovalRequest, Run).join(Run, Run.id == ApprovalRequest.entity_id).filter(ApprovalRequest.entity_type == "RUN_OVERRIDE").order_by(ApprovalRequest.created_at.desc())
    if user.role != "ADMIN":
        allowed = get_accessible_partner_ids(user)
        if allowed is not None:
            query = query.filter(Run.partner_id.in_(allowed)) if allowed else query.filter(Run.id == "__none__")
    return [
        {
            "id": request.id,
            "run_id": request.entity_id,
            "partner_id": run.partner_id,
            "raw_file_name": run.raw_file_name,
            "run_status": run.status,
            "status": request.status,
            "maker_id": request.maker_id,
            "checker_id": request.checker_id,
            "payload": request.payload_json,
            "comment": request.comment,
            "created_at": request.created_at.isoformat(),
            "decided_at": request.decided_at.isoformat() if request.decided_at else None,
        }
        for request, run in query.all()
    ]


@router.post("/approvals/{approval_id}/decide")
def decide_run_approval(
    approval_id: int,
    payload: ApprovalDecision,
    checker: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    request = db.query(ApprovalRequest).filter(ApprovalRequest.id == approval_id, ApprovalRequest.entity_type == "RUN_OVERRIDE").first()
    if request is None:
        raise HTTPException(status_code=404, detail="Run approval request not found")
    if request.status != "PENDING":
        raise HTTPException(status_code=400, detail="Run approval request is already decided")
    if request.maker_id == checker.id:
        raise HTTPException(status_code=403, detail="Maker cannot decide their own run decision")
    run = db.query(Run).filter(Run.id == request.entity_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    enforce_partner_scope(checker, run.partner_id)
    request.status = "APPROVED" if payload.decision == "APPROVE" else "REJECTED"
    request.checker_id = checker.id
    request.comment = payload.comment
    request.decided_at = datetime.now(timezone.utc)
    requested_decision = (request.payload_json or {}).get("requested_decision")
    if payload.decision == "APPROVE":
        run.reviewed_by = checker.id
        run.review_comment = payload.comment
        if requested_decision == "APPROVE":
            run.status = "RUNNING"
            run.current_step = (request.payload_json or {}).get("stop_step", run.current_step)
        else:
            run.status = "REJECTED_BY_USER"
    log_audit(db, user_id=checker.id, action="RUN_DECISION_APPROVED" if payload.decision == "APPROVE" else "RUN_DECISION_REJECTED", entity_type="APPROVAL_REQUEST", entity_id=request.id, new_value={"run_id": run.id, "request_status": request.status, "requested_decision": requested_decision, "comment": payload.comment})
    db.commit()
    if payload.decision == "APPROVE" and requested_decision == "APPROVE":
        process_pipeline.delay(run.id)
    if run.status == "REJECTED_BY_USER":
        notify_run_event(db, run, "RUN_REJECTED")
        db.commit()
    return {"id": request.id, "run_id": run.id, "status": request.status, "run_status": run.status, "checker_id": request.checker_id, "comment": request.comment}


@router.post("/{run_id}/evaluate-tolerances")
def evaluate_tolerances(
    run_id: str,
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    run = db.query(Run).filter(Run.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    enforce_partner_scope(user, run.partner_id)
    try:
        results = evaluate_run_tolerances(db, run_id=run_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return {"run_id": run_id, "metrics": [serialize_tolerance_result(result) for result in results]}


@router.get("")
def list_runs(
    status_filter: str | None = Query(default=None, alias="status"),
    partner_id: int | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    user: User = Depends(require_roles("ADMIN", "DATA_OPS", "ANALYST", "READ_ONLY")),
    db: Session = Depends(get_db),
) -> list[dict]:
    if date_from and date_to and date_to < date_from:
        raise HTTPException(status_code=400, detail="date_to must be on or after date_from")
    product = func.upper(func.coalesce(Run.product_code, Campaign.product_code))
    numbered_runs = db.query(
        Run.id.label("run_id"),
        func.row_number().over(
            partition_by=(Run.partner_id, product),
            order_by=(Run.created_at.asc(), Run.id.asc()),
        ).label("run_number"),
    ).join(Campaign, Campaign.id == Run.campaign_id).subquery()
    query = db.query(Run, numbered_runs.c.run_number).join(numbered_runs, numbered_runs.c.run_id == Run.id).order_by(Run.created_at.desc(), Run.id.desc())
    allowed = get_accessible_partner_ids(user)
    if allowed is not None:
        query = query.filter(Run.partner_id.in_(allowed)) if allowed else query.filter(Run.id == "__none__")
    if partner_id is not None:
        enforce_partner_scope(user, partner_id)
        query = query.filter(Run.partner_id == partner_id)
    if status_filter:
        query = query.filter(Run.status == status_filter.strip().upper())
    if date_from:
        query = query.filter(Run.received_date >= date_from.isoformat())
    if date_to:
        query = query.filter(Run.received_date <= date_to.isoformat())

    runs = query.limit(limit).all()
    if not runs:
        return []

    run_ids = [run.id for run, _ in runs]
    partner_ids = {run.partner_id for run, _ in runs}
    campaign_ids = {run.campaign_id for run, _ in runs}
    partners = {item.id: item for item in db.query(Partner).filter(Partner.id.in_(partner_ids)).all()}
    campaigns = {item.id: item for item in db.query(Campaign).filter(Campaign.id.in_(campaign_ids)).all()}
    metrics_by_run: dict[str, list[RunStepMetric]] = defaultdict(list)
    for metric in db.query(RunStepMetric).filter(RunStepMetric.run_id.in_(run_ids)).all():
        metrics_by_run[metric.run_id].append(metric)
    counts_by_run = {
        run_id: {"total": total or 0, "mail": mailed or 0, "rejected": rejected or 0, "pending": pending or 0}
        for run_id, total, mailed, rejected, pending in db.query(
            ProspectRecord.run_id,
            func.count(ProspectRecord.id),
            func.sum(case((ProspectRecord.status == "MAILED", 1), else_=0)),
            func.sum(case((ProspectRecord.status.notin_(["MAILED", "PASSED"]), 1), else_=0)),
            func.sum(case((ProspectRecord.status == "PASSED", 1), else_=0)),
        ).filter(ProspectRecord.run_id.in_(run_ids)).group_by(ProspectRecord.run_id).all()
    }

    result = []
    for run, run_number in runs:
        partner = partners.get(run.partner_id)
        campaign = campaigns.get(run.campaign_id)
        metrics = metrics_by_run.get(run.id, [])
        run_counts = counts_by_run.get(run.id, {"total": 0, "mail": 0, "rejected": 0, "pending": 0})
        intake = next((metric for metric in metrics if metric.step_name == "INTAKE"), None)
        tolerance_breaches = [
            {"step_name": metric.step_name, "status": metric.tolerance_status}
            for metric in metrics
            if metric.tolerance_status in {"WARN", "STOP", "NOT_CONFIGURED"}
        ]
        result.append({
            **_serialize_run(run),
            "run_number": run_number,
            "product_code": (run.product_code or (campaign.product_code if campaign else None) or "").upper() or None,
            "partner_name": partner.name if partner else None,
            "partner_code": partner.code if partner else None,
            "campaign_name": campaign.name if campaign else None,
            "counts": {
                "input": intake.in_count if intake else run_counts["total"],
                "mail": run_counts["mail"],
                "rejected": run_counts["rejected"],
                "pending": run_counts["pending"],
            },
            "tolerance_breaches": tolerance_breaches,
        })
    return result


@router.get("/{run_id}/metrics")
def get_run_metrics(
    run_id: str,
    user: User = Depends(require_roles("ADMIN", "DATA_OPS", "ANALYST", "READ_ONLY")),
    db: Session = Depends(get_db),
) -> dict:
    run = db.query(Run).filter(Run.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    enforce_partner_scope(user, run.partner_id)
    metrics = db.query(RunStepMetric).filter(RunStepMetric.run_id == run_id).order_by(RunStepMetric.id).all()
    return {"run_id": run_id, "metrics": [_serialize_run_metric(db, run, metric) for metric in metrics]}


@router.get("/{run_id}/records")
def get_run_records(
    run_id: str,
    status: str | None = None,
    step: str | None = None,
    limit: int = 500,
    user: User = Depends(require_roles("ADMIN", "DATA_OPS", "ANALYST", "READ_ONLY")),
    db: Session = Depends(get_db),
) -> dict:
    """Return record outcomes and compact lineage for an authorized run viewer."""
    run = db.query(Run).filter(Run.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    enforce_partner_scope(user, run.partner_id)
    limit = max(1, min(limit, 2000))
    query = db.query(ProspectRecord).filter(ProspectRecord.run_id == run_id).order_by(ProspectRecord.raw_row_num)
    if status:
        query = query.filter(ProspectRecord.status == status.upper())
    if step:
        query = query.filter(ProspectRecord.final_step == step.upper())
    records = query.limit(limit).all()
    lineages_by_record: dict[str, list[RecordLineage]] = defaultdict(list)
    if records:
        record_ids = [record.id for record in records]
        for item in db.query(RecordLineage).filter(RecordLineage.record_id.in_(record_ids)).order_by(RecordLineage.id).all():
            lineages_by_record[item.record_id].append(item)
    result = []
    for record in records:
        values = {
            "first_name": record.first_name,
            "last_name": record.last_name,
            "address_1": record.address_1,
            "city": record.city,
            "state": record.state,
            "zip_code": record.zip_code,
        }
        lineage = lineages_by_record.get(record.id, [])
        reason_codes = record.reason_codes_json or []
        result.append({
            "record_id": record.id,
            "input_row": record.raw_row_num + 1,
            "status": record.status,
            "final_step": record.final_step,
            "reason_code": record.reason_code,
            "reason_codes": reason_codes,
            "reason_details": [describe_reason(code, values) for code in reason_codes],
            "survivor_record_id": record.survivor_record_id,
            "match_key": record.match_key,
            "values": values if user.role in {"ADMIN", "DATA_OPS"} else mask_pii_record(values, user.role),
            "lineage": [{"step": item.step_name, "status": item.status, "reason_code": item.reason_code, "reason_codes": item.reason_codes_json or [], "reason_details": [describe_reason(code, values) for code in (item.reason_codes_json or [])]} for item in lineage],
        })
    return {"run_id": run_id, "records": result, "returned": len(result), "limit": limit}


@router.get("/{run_id}/report")
def get_run_report(
    run_id: str,
    user: User = Depends(require_roles("ADMIN", "DATA_OPS", "ANALYST", "READ_ONLY")),
    db: Session = Depends(get_db),
) -> dict:
    """Return an aggregate waterfall report without exposing customer fields."""
    run = db.query(Run).filter(Run.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    enforce_partner_scope(user, run.partner_id)

    metrics = db.query(RunStepMetric).filter(RunStepMetric.run_id == run_id).order_by(RunStepMetric.id).all()
    record_counts = db.query(
        func.count(ProspectRecord.id),
        func.sum(case((ProspectRecord.status == "MAILED", 1), else_=0)),
        func.sum(case((ProspectRecord.status == "PASSED", 1), else_=0)),
    ).filter(ProspectRecord.run_id == run_id).one()
    rejected_rows = db.query(
        ProspectRecord.final_step,
        ProspectRecord.reason_code,
        func.count(ProspectRecord.id),
    ).filter(
        ProspectRecord.run_id == run_id,
        ProspectRecord.status.notin_(["MAILED", "PASSED"]),
    ).group_by(ProspectRecord.final_step, ProspectRecord.reason_code).all()
    intake = next((metric for metric in metrics if metric.step_name == "INTAKE"), None)
    record_total, final_mail_count, pending_count = record_counts
    final_mail_count = final_mail_count or 0
    pending_count = pending_count or 0
    rejects_by_step_and_reason: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for step_name, reason_code, count in rejected_rows:
        reason = reason_code or "UNKNOWN"
        rejects_by_step_and_reason[step_name][reason] += count
    missing_reason_rows = db.query(ProspectRecord.final_step, ProspectRecord.reason_codes_json).filter(
        ProspectRecord.run_id == run_id,
        ProspectRecord.status.notin_(["MAILED", "PASSED"]),
        ProspectRecord.reason_code.is_(None),
    ).all()
    for step_name, reason_codes in missing_reason_rows:
        fallback_reason = (reason_codes or ["UNKNOWN"])[0]
        rejects_by_step_and_reason[step_name]["UNKNOWN"] -= 1
        rejects_by_step_and_reason[step_name][fallback_reason] += 1

    total_rejects = sum(sum(reasons.values()) for reasons in rejects_by_step_and_reason.values())
    raw_in = intake.in_count if intake else record_total
    output_ready = run.status == "COMPLETED"
    binding = run.pipeline_binding
    pipeline = db.get(PipelineVersion, binding.version_id) if binding else None
    steps = pipeline.steps if pipeline else DEFAULT_STEPS
    if not binding and run.status == "COMPLETED" and all(m.step_name != "TOLERANCE" for m in metrics):
        steps = [m.step_name for m in metrics]
    stage_names = {operation: name for name, operations in PIPELINE_STAGES.items() for operation in operations}
    if pipeline:
        custom_stage_rows = db.query(WidgetRelease.step, CustomWidgetDefinition.stage_key).join(
            PipelineWidget, PipelineWidget.widget_id == WidgetRelease.id
        ).join(CustomWidgetDefinition, CustomWidgetDefinition.widget_release_id == WidgetRelease.id).filter(
            PipelineWidget.pipeline_id == pipeline.id
        ).all()
        stage_names.update({step: stage for step, stage in custom_stage_rows})
    skipped = set(skipped_steps(db, pipeline)) if pipeline else set()
    stages = []
    for step in steps:
        name = stage_names.get(step, "Pipeline")
        if stages and stages[-1]["name"] == name:
            stages[-1]["operations"].append(step)
            stages[-1]["skipped"] = all(operation in skipped for operation in stages[-1]["operations"])
        else:
            stages.append({"name": name, "operations": [step], "skipped": step in skipped})
    delivery = None
    if user.role in {"ADMIN", "DATA_OPS"} and run.status in OUTCOMES and not run.data_purged:
        delivery = delivery_options(db.get(Partner, run.partner_id))
    return {
        "delivery": delivery,
        "stages": stages,
        "run_id": run.id,
        "status": run.status,
        "raw_in": raw_in,
        "final_mail_count": final_mail_count,
        "reject_count": total_rejects,
        "pending_count": pending_count,
        "output_ready": output_ready,
        "reconciliation": {
            "expected_reject_count": max(0, raw_in - final_mail_count) if output_ready else None,
            "reconciled": raw_in == final_mail_count + total_rejects if output_ready else None,
        },
        "metrics": [_serialize_run_metric(db, run, metric) for metric in metrics],
        "rejects_by_step_and_reason": {
            step: dict(reasons) for step, reasons in rejects_by_step_and_reason.items()
        },
    }


def _report_run(db: Session, user: User, run_id: str, *, lock=False) -> Run:
    query = db.query(Run).filter_by(id=run_id)
    run = (query.with_for_update() if lock else query).first()
    if not run:
        raise HTTPException(404, "Run not found")
    enforce_partner_scope(user, run.partner_id)
    if run.data_purged or run.status not in OUTCOMES:
        raise HTTPException(409, "Reports require a finished run with retained data.")
    return run


def _pdf(db: Session, run: Run) -> bytes:
    try:
        return report_bytes(db, run)
    except Exception as exc:
        raise HTTPException(503, "Could not prepare the PDF. Please try again later.") from exc


@router.get("/{run_id}/report.pdf")
def download_report_pdf(
    run_id: str, user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
):
    run = _report_run(db, user, run_id)
    return Response(_pdf(db, run), media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="run-{run.id}.pdf"',
        "Cache-Control": "private, no-store",
    })


class ReportConfirmation(BaseModel):
    recipient: str
    status: str


@router.post("/{run_id}/report/email", status_code=202)
def email_run_report(
    run_id: str, confirmation: ReportConfirmation,
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db),
):
    run = _report_run(db, user, run_id, lock=True)
    partner = db.get(Partner, run.partner_id)
    options = delivery_options(partner)
    if options["issue"]:
        raise HTTPException(409, options["issue"])
    if confirmation.recipient != options["recipient"] or confirmation.status != run.status:
        raise HTTPException(409, "Run or contact changed. Refresh and confirm again.")
    outcome = send_pdf(run, options["recipient"], _pdf(db, run))
    log_audit(db, user_id=user.id, entity_type="RUN", entity_id=run.id,
              action="RUN_REPORT_EMAIL_" + outcome,
              new_value={"partner_id": run.partner_id, "status": run.status})
    db.commit()
    if outcome == "UNKNOWN":
        raise HTTPException(504, "Delivery status unknown. Check SendGrid before resending.")
    if outcome == "REJECTED":
        raise HTTPException(502, "SendGrid rejected the email. Check sender and account settings.")
    return {"status": outcome}


@router.get("/{run_id}/downloads/{file_kind}")
def download_run_output(
    run_id: str,
    file_kind: str,
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Download a completed run's final mail or reject file with RBAC checks."""
    run = db.query(Run).filter(Run.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    enforce_partner_scope(user, run.partner_id)
    uri_by_kind = {"mail": run.mail_file_uri, "rejects": run.rejects_file_uri}
    if file_kind not in uri_by_kind:
        raise HTTPException(status_code=400, detail="file_kind must be mail or rejects")
    uri = uri_by_kind[file_kind]
    if not uri:
        raise HTTPException(status_code=404, detail=f"{file_kind.title()} file is not available for this run")
    try:
        data = storage_client.get_bytes(uri)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Output file is no longer available") from exc
    filename = f"{run.id}_{'mail' if file_kind == 'mail' else 'rejects'}.csv"
    return StreamingResponse(iter([data]), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})
