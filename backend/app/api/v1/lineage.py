"""Read-only record lineage inspection APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, get_accessible_partner_ids, mask_pii_record, require_roles
from app.db.models import Partner, ProspectRecord, RecordLineage, Run, User
from app.db.session import get_db

router = APIRouter(prefix="/api/v1/lineage", tags=["Record Lineage"])

_PRIVILEGED_ROLES = {"ADMIN", "DATA_OPS"}
_SENSITIVE_SNAPSHOT_PARTS = (
    "address",
    "city",
    "customer",
    "dob",
    "email",
    "first",
    "last",
    "name",
    "phone",
    "policy",
    "state",
    "zip",
)


def _mask_snapshot(value: Any, role: str, key: str | None = None) -> Any:
    """Mask PII in arbitrary before/after snapshots for non-privileged users."""
    if role in _PRIVILEGED_ROLES:
        return value
    if isinstance(value, dict):
        return {str(item_key): _mask_snapshot(item_value, role, str(item_key)) for item_key, item_value in value.items()}
    if isinstance(value, list):
        return [_mask_snapshot(item, role, key) for item in value]
    if key and any(part in key.lower() for part in _SENSITIVE_SNAPSHOT_PARTS):
        return "[MASKED]" if value not in (None, "") else value
    return value


def _serialize_datetime(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _serialize_lineage_record(record: ProspectRecord, run: Run, partner: Partner | None, user: User, db: Session) -> dict:
    values = {
        "first_name": record.first_name,
        "last_name": record.last_name,
        "address_1": record.address_1,
        "address_2": record.address_2,
        "city": record.city,
        "state": record.state,
        "zip_code": record.zip_code,
        "dob": record.dob,
    }
    events = (
        db.query(RecordLineage)
        .filter(RecordLineage.record_id == record.id)
        .order_by(RecordLineage.id)
        .all()
    )
    return {
        "record_id": record.id,
        "input_row": record.raw_row_num + 1,
        "status": record.status,
        "final_step": record.final_step,
        "reason_code": record.reason_code,
        "reason_codes": record.reason_codes_json or [],
        "survivor_record_id": record.survivor_record_id,
        "values": values if user.role in _PRIVILEGED_ROLES else {
            key: _mask_snapshot(value, user.role, key) for key, value in mask_pii_record(values, user.role).items()
        },
        "run": {
            "run_id": run.id,
            "partner_id": run.partner_id,
            "partner_name": partner.name if partner else None,
            "raw_file_name": run.raw_file_name,
            "received_date": run.received_date,
            "status": run.status,
            "ruleset_version_id": run.ruleset_version_id,
            "reference_version_ids": run.reference_version_ids or {},
            "raw_checksum_sha256": run.raw_checksum_sha256,
        },
        "lineage": [
            {
                "id": event.id,
                "step": event.step_name,
                "status": event.status,
                "reason_code": event.reason_code,
                "reason_codes": event.reason_codes_json or [],
                "match_key": event.match_key,
                "suppression_rule_id": event.suppression_rule_id,
                "before": _mask_snapshot(event.before_snapshot_json or {}, user.role),
                "after": _mask_snapshot(event.after_snapshot_json or {}, user.role),
                "created_at": _serialize_datetime(event.created_at),
            }
            for event in events
        ],
    }


@router.get("")
def query_lineage(
    record_id: str | None = Query(default=None),
    run_id: str | None = Query(default=None),
    file_name: str | None = Query(default=None, min_length=1, max_length=255),
    partner_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=500),
    user: User = Depends(require_roles("ADMIN", "DATA_OPS", "ANALYST", "READ_ONLY")),
    db: Session = Depends(get_db),
) -> dict:
    """Find records and return their complete append-only processing trail."""
    if not any(value for value in (record_id, run_id, file_name, partner_id)):
        raise HTTPException(status_code=400, detail="Provide record_id, run_id, file_name, or partner_id")

    query = db.query(ProspectRecord, Run).join(Run, Run.id == ProspectRecord.run_id)
    allowed = get_accessible_partner_ids(user)
    if allowed is not None:
        query = query.filter(Run.partner_id.in_(allowed)) if allowed else query.filter(Run.id == "__none__")
    if record_id:
        query = query.filter(ProspectRecord.id == record_id.strip())
    if run_id:
        query = query.filter(Run.id == run_id.strip())
    if file_name:
        query = query.filter(Run.raw_file_name.ilike(f"%{file_name.strip()}%"))
    if partner_id is not None:
        enforce_partner_scope(user, partner_id)
        query = query.filter(Run.partner_id == partner_id)

    rows = query.order_by(Run.created_at.desc(), ProspectRecord.raw_row_num).limit(limit).all()
    partners = {partner.id: partner for partner in db.query(Partner).filter(Partner.id.in_({run.partner_id for _, run in rows})).all()}
    return {
        "filters": {"record_id": record_id, "run_id": run_id, "file_name": file_name, "partner_id": partner_id},
        "records": [_serialize_lineage_record(record, run, partners.get(run.partner_id), user, db) for record, run in rows],
        "returned": len(rows),
        "limit": limit,
    }
