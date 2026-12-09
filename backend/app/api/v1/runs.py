"""Run intake APIs for Data Operations users."""

from __future__ import annotations

from datetime import date
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, require_roles
from app.db.models import Campaign, Partner, ReferenceVersion, RulesetVersion, Run, User
from app.db.session import get_db
from app.services.audit import log_audit
from app.services.storage import storage_client

router = APIRouter(prefix="/api/v1/runs", tags=["Pipeline Runs"])

SUPPORTED_EXTENSIONS = {".csv", ".xlsx"}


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
        "created_at": run.created_at.isoformat() if run.created_at else None,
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
    """Store an unchanged partner file and create its queued Run record.

    Detailed content validation and pipeline execution are intentionally handled
    by later tickets. This endpoint only owns intake metadata and raw archival.
    """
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
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", original_name)
    run_id = str(uuid4())
    storage_uri = storage_client.put_bytes(f"raw/{partner_id}/{campaign_id}/{run_id}_{safe_name}", data)
    checksum = storage_client.sha256_bytes(data)

    ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED", RulesetVersion.is_active.is_(True)).order_by(RulesetVersion.version_number.desc()).first()
    if not ruleset:
        raise HTTPException(status_code=409, detail="No published ruleset is available for this run")
    references = db.query(ReferenceVersion).filter(ReferenceVersion.status == "PUBLISHED", ReferenceVersion.is_active.is_(True)).all()
    reference_version_ids = {reference.ref_type: reference.id for reference in references}

    run = Run(
        id=run_id,
        partner_id=partner_id,
        campaign_id=campaign_id,
        ruleset_version_id=ruleset.id,
        reference_version_ids=reference_version_ids,
        status="QUEUED",
        current_step="INTAKE",
        raw_file_name=original_name,
        raw_file_uri=storage_uri,
        raw_checksum_sha256=checksum,
        received_date=parsed_received_date.isoformat(),
        triggered_by=user.id,
    )
    db.add(run)
    db.flush()
    log_audit(
        db,
        user_id=user.id,
        action="PARTNER_FILE_UPLOADED",
        entity_type="RUN",
        entity_id=run.id,
        new_value={"partner_id": partner_id, "campaign_id": campaign_id, "file_name": original_name, "checksum_sha256": checksum, "status": run.status},
    )
    db.commit()
    return _serialize_run(run)
