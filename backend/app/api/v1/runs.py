"""Run intake APIs for Data Operations users."""

from __future__ import annotations

from datetime import date
import io
import re
from uuid import uuid4

import polars as pl
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, get_accessible_partner_ids, require_roles
from app.db.models import Campaign, Partner, PartnerLayout, ReferenceVersion, RulesetVersion, Run, RunStepMetric, User
from app.db.session import get_db
from app.services.audit import log_audit
from app.services.deduplication import deduplicate_run
from app.services.suppression import suppress_run
from app.services.tolerance import evaluate_run_tolerances, serialize_tolerance_result
from app.services.storage import storage_client

router = APIRouter(prefix="/api/v1/runs", tags=["Pipeline Runs"])

SUPPORTED_EXTENSIONS = {".csv", ".xlsx"}
# These are the fixed standard-schema fields needed to map a file into the
# pipeline. Record-level validation rules remain database-configured in MKT-6.
INTAKE_REQUIRED_STANDARD_FIELDS = ("first_name", "last_name", "address_1", "city", "state", "zip")


def _inspect_file(data: bytes, extension: str) -> tuple[list[str], int]:
    """Read only intake structure; detailed record validation belongs to MKT-6."""
    if extension == ".csv":
        frame = pl.read_csv(io.BytesIO(data), infer_schema_length=0)
        return frame.columns, frame.height
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    rows = list(workbook.active.values)
    if not rows:
        return [], 0
    headers = [str(value).strip() for value in rows[0] if value is not None and str(value).strip()]
    return headers, max(len(rows) - 1, 0)


def _intake_reason(data: bytes, extension: str, layout: PartnerLayout | None, ruleset: RulesetVersion) -> str | None:
    if not data:
        return "Uploaded file is empty"
    try:
        columns, row_count = _inspect_file(data, extension)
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
        "reference_version_ids": run.reference_version_ids or {},
        "intake_rejection_reason": run.intake_rejection_reason,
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


def _serialize_run_metric(metric) -> dict:
    return {
        "id": metric.id,
        "step_name": metric.step_name,
        "metric_name": metric.metric_name,
        "in_count": metric.in_count,
        "passed_count": metric.passed_count,
        "changed_count": metric.changed_count,
        "rejected_count": metric.rejected_count,
        "tolerance_status": metric.tolerance_status,
        "reason_breakdown": metric.reason_breakdown_json or {},
        "created_at": metric.created_at.isoformat() if metric.created_at else None,
    }


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_partner_file(
    file: UploadFile = File(...),
    partner_id: int = Form(...),
    campaign_id: int = Form(...),
    received_date: str = Form(...),
    user: User = Depends(require_roles("ADMIN", "DATA_OPS")),
    db: Session = Depends(get_db),
) -> dict:
    """Archive the raw file and create either a queued or rejected intake Run."""
    enforce_partner_scope(user, partner_id)
    partner = db.query(Partner).filter(Partner.id == partner_id, Partner.is_active.is_(True)).first()
    if not partner:
        raise HTTPException(status_code=404, detail="Active partner not found")
    campaign = db.query(Campaign).filter(Campaign.id == campaign_id, Campaign.partner_id == partner_id).first()
    if not campaign:
        raise HTTPException(status_code=400, detail="Campaign does not belong to the selected partner")

    try:
        parsed_received_date = date.fromisoformat(received_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="received_date must use YYYY-MM-DD format") from exc

    original_name = file.filename or ""
    extension = "." + original_name.rsplit(".", 1)[-1].lower() if "." in original_name else ""
    if extension not in SUPPORTED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Only CSV and XLSX files are supported")
    data = await file.read()

    ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED", RulesetVersion.is_active.is_(True)).order_by(RulesetVersion.version_number.desc()).first()
    if not ruleset:
        raise HTTPException(status_code=409, detail="No published ruleset is available for this run")
    layout = db.query(PartnerLayout).filter(PartnerLayout.partner_id == partner_id, PartnerLayout.is_active.is_(True)).order_by(PartnerLayout.version.desc()).first()
    rejection_reason = _intake_reason(data, extension, layout, ruleset)

    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", original_name)
    run_id = str(uuid4())
    storage_uri = storage_client.put_bytes(f"raw/{partner_id}/{campaign_id}/{run_id}_{safe_name}", data)
    checksum = storage_client.sha256_bytes(data)

    references = db.query(ReferenceVersion).filter(ReferenceVersion.status == "PUBLISHED", ReferenceVersion.is_active.is_(True)).all()
    reference_version_ids = {reference.ref_type: reference.id for reference in references}

    run = Run(
        id=run_id,
        partner_id=partner_id,
        campaign_id=campaign_id,
        ruleset_version_id=ruleset.id,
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
    log_audit(
        db,
        user_id=user.id,
        action="PARTNER_FILE_REJECTED" if rejection_reason else "PARTNER_FILE_UPLOADED",
        entity_type="RUN",
        entity_id=run.id,
        new_value={"partner_id": partner_id, "campaign_id": campaign_id, "file_name": original_name, "checksum_sha256": checksum, "status": run.status, "rejection_reason": rejection_reason},
    )
    db.commit()
    return _serialize_run(run)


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
    if run.status in {"REJECTED_INTAKE", "REJECTED_BY_USER", "COMPLETED"}:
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
    if run.status in {"REJECTED_INTAKE", "REJECTED_BY_USER", "COMPLETED"}:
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
    user: User = Depends(require_roles("ADMIN", "DATA_OPS", "ANALYST", "READ_ONLY")),
    db: Session = Depends(get_db),
) -> list[dict]:
    query = db.query(Run).order_by(Run.created_at.desc())
    allowed = get_accessible_partner_ids(user)
    if allowed is not None:
        query = query.filter(Run.partner_id.in_(allowed)) if allowed else query.filter(Run.id == "__none__")
    return [_serialize_run(run) for run in query.limit(100).all()]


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
    return {"run_id": run_id, "metrics": [_serialize_run_metric(metric) for metric in metrics]}
