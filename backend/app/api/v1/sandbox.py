"""Non-destructive rules sandbox for historical pipeline runs."""

from __future__ import annotations

import io
import hashlib
from pathlib import PurePath

import polars as pl
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import String, cast
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, get_accessible_partner_ids, require_roles
from app.db.models import (
    Campaign,
    PartnerLayout,
    DeceasedRecord,
    DoNotMailRecord,
    InactiveBankCustomer,
    Policyholder,
    ProspectRecord,
    PriorResponder,
    ReferenceVersion,
    Run,
    RunStepMetric,
    RulesetVersion,
    SandboxSimulation,
    ToleranceRule,
    User,
)
from app.db.session import get_db
from app.services.audit import log_audit
from app.services.storage import storage_client
from app.services.validation import validate_records
from app.services.hygiene import standardize_records
from app.services.cass import process_cass_records
from app.services.ncoa import process_ncoa_records
from app.services.match_key import generate_match_key
from app.services.reference_scope import reference_key
from app.services.suppression import find_suppression_reasons

router = APIRouter(prefix="/api/v1/sandbox", tags=["Rules Sandbox"])


def _reference_version_by_saved_id(db: Session, reference_id: object) -> ReferenceVersion | None:
    """Resolve IDs stored in historical run JSON across legacy DB ID types.

    Older deployments may have a UUID reference_versions.id while newer
    schemas use integer IDs. Casting the column to text avoids PostgreSQL's
    uuid/integer versus varchar comparison error for these saved JSON values.
    """
    if reference_id is None:
        return None
    return db.query(ReferenceVersion).filter(
        cast(ReferenceVersion.id, String) == str(reference_id)
    ).first()


def _pinned_reference_ids(pinned: dict, ref_type: str, product_code: str | None) -> list[object]:
    """Return legacy and scoped reference pins in most-specific-first order."""
    keys = [ref_type]
    product = product_code.strip().upper() if product_code else None
    if product:
        product_key = reference_key(ref_type, product)
        keys.append(product_key)
        keys.extend(sorted(key for key in pinned if key.startswith(f"{product_key}:LIST:")))
    keys.extend(sorted(key for key in pinned if key.startswith(f"{ref_type}:GLOBAL:LIST:")))
    return [pinned[key] for key in dict.fromkeys(keys) if pinned.get(key) is not None]

METRICS = ("total_records", "valid_records", "rejected_records", "duplicate_records", "suppressed_records", "selected_records")


class SandboxTolerance(BaseModel):
    step_name: str = Field(min_length=1, max_length=64)
    metric_name: str = Field(default="reject_rate", min_length=1, max_length=64)
    warn_threshold_pct: float = Field(ge=0, le=100)
    stop_threshold_pct: float = Field(ge=0, le=100)

    @field_validator("step_name", "metric_name")
    @classmethod
    def normalise_name(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("stop_threshold_pct")
    @classmethod
    def stop_after_warn(cls, value: float, info):
        warn = info.data.get("warn_threshold_pct")
        if warn is not None and value < warn:
            raise ValueError("Stop threshold must be greater than or equal to warn threshold")
        return value


class SandboxSimulationRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=36)
    validation_rules: dict = Field(default_factory=dict)
    hygiene_rules: dict = Field(default_factory=dict)
    match_key_config: dict = Field(default_factory=dict)
    scoring_config: dict = Field(default_factory=dict)
    tolerances: list[SandboxTolerance] = Field(default_factory=list)


def _normalise(value: object) -> str:
    return " ".join(str(value or "").upper().strip().split())


def _ruleset_payload(item: RulesetVersion | None) -> dict:
    if not item:
        return {"version_id": None, "version_number": None, "validation_rules": {}, "hygiene_rules": {}, "match_key_config": {}, "scoring_config": {}}
    return {
        "version_id": item.id,
        "version_number": item.version_number,
        "validation_rules": item.validation_rules_json or {},
        "hygiene_rules": item.hygiene_rules_json or {},
        "match_key_config": item.match_key_config_json or {},
        "scoring_config": item.scoring_config_json or {},
    }


def _scope_run(db: Session, user: User, run_id: str) -> Run:
    run = db.query(Run).filter(Run.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Historical run not found")
    enforce_partner_scope(user, run.partner_id)
    return run


def _read_input(uri: str, filename: str) -> pl.DataFrame:
    data = storage_client.get_bytes(uri)
    extension = PurePath(filename or uri).suffix.lower()
    if extension == ".parquet":
        return pl.read_parquet(io.BytesIO(data))
    if extension in {".xlsx", ".xls"}:
        import openpyxl

        workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows = list(workbook.active.values)
        return pl.DataFrame(rows[1:], schema=[str(value) for value in rows[0]]) if rows else pl.DataFrame()
    return pl.read_csv(io.BytesIO(data), infer_schema=False)


def _field(row: dict, *names: str) -> object:
    for name in names:
        if name in row:
            return row[name]
    return ""


def _match_key(row: dict, fields: list[str]) -> str:
    return "|".join(_normalise(_field(row, field)) for field in fields)


def _original_summary(db: Session, run_id: str, raw_count: int | None = None) -> dict:
    metrics = db.query(RunStepMetric).filter(RunStepMetric.run_id == run_id).all()
    by_step = {metric.step_name.upper(): metric for metric in metrics}
    validation = by_step.get("VALIDATION")
    dedupe = by_step.get("DEDUPLICATION")
    suppression = by_step.get("SUPPRESSION")
    selection = by_step.get("SELECTION")
    total = (metrics[0].in_count if metrics else None) or raw_count or 0
    return {
        "total_records": total,
        "valid_records": validation.passed_count if validation else 0,
        "rejected_records": validation.rejected_count if validation else 0,
        "duplicate_records": dedupe.rejected_count if dedupe else 0,
        "suppressed_records": suppression.rejected_count if suppression else 0,
        "selected_records": selection.passed_count if selection else 0,
        "metrics_available": bool(metrics),
    }


def _historical_exclusion_keys(db: Session, run: Run) -> set[str]:
    """Load only the exclusion records pinned to the historical run.

    Using currently active reference rows here would make replay results change
    when an administrator publishes a newer dataset, which violates lineage.
    """
    reference_ids = [value for value in (run.reference_version_ids or {}).values()] if isinstance(run.reference_version_ids, dict) else []
    if not reference_ids:
        return set()
    keys: set[str] = set()
    for model in (Policyholder, DeceasedRecord, InactiveBankCustomer, DoNotMailRecord, PriorResponder):
        keys.update(row.match_key for row in db.query(model.match_key).filter(model.reference_version_id.in_(reference_ids)).all())
    return keys


def _simulate(db: Session, run: Run, rules: SandboxSimulationRequest, frame: pl.DataFrame) -> dict:
    rows = frame.to_dicts()
    total = len(rows)
    validation_date = (run.started_at or run.created_at).date()
    validation = validate_records(rows, rules.validation_rules or {}, today=validation_date)
    passed = [row for row, result in zip(rows, validation) if result.passed]
    valid = len(passed)
    def persisted_view(row: dict) -> dict:
        return {
            "first_name": row.get("first_name"),
            "last_name": row.get("last_name"),
            "address_1": row.get("address_1"),
            "address_2": row.get("address_2"),
            "city": row.get("city"),
            "state": row.get("state"),
            "zip": row.get("zip") or row.get("zip_code"),
            "dob": row.get("dob"),
            "last_mailed_date": row.get("last_mailed_date"),
        }

    standardized = [persisted_view(result.standardized_record) for result in standardize_records([persisted_view(row) for row in passed], rules.hygiene_rules or {})]

    campaign = db.query(Campaign).filter(Campaign.id == run.campaign_id).first()
    if campaign is None:
        raise ValueError("Historical campaign is unavailable")
    pinned = run.reference_version_ids if isinstance(run.reference_version_ids, dict) else {}

    def pinned_reference(ref_type: str) -> tuple[int, pl.DataFrame]:
        candidates = _pinned_reference_ids(pinned, ref_type, run.product_code or campaign.product_code)
        versions = [
            version for candidate in candidates
            if (version := _reference_version_by_saved_id(db, candidate)) is not None
            and version.ref_type == ref_type
        ]
        version = max(versions, key=lambda item: (item.version_number, item.id), default=None)
        storage_uri = pinned.get(f"{ref_type}_S3_KEY") or (version.storage_uri if version else None)
        if not storage_uri:
            raise ValueError(f"Historical {ref_type} reference version is unavailable")
        data = storage_client.get_bytes(storage_uri)
        reference = pl.read_parquet(io.BytesIO(data)) if storage_uri.lower().endswith(".parquet") else pl.read_csv(io.BytesIO(data), infer_schema=False)
        return (version.id if version else 0), reference

    cass_id, cass_reference = pinned_reference("CASS")
    cass_results = process_cass_records(standardized, cass_reference, reference_version_id=cass_id)
    cass_passed = [persisted_view(result.processed_record) for result in cass_results if result.dpv_status not in {"NOT_DELIVERABLE", "UNVERIFIED"}]
    cass_rejected = len(cass_results) - len(cass_passed)
    ncoa_id, ncoa_reference = pinned_reference("NCOA")
    moved = [persisted_view(result.processed_record) for result in process_ncoa_records(cass_passed, ncoa_reference, reference_version_id=ncoa_id)]

    keyed = [(row, generate_match_key(row, rules.match_key_config or {}).match_key) for row in moved]
    historical_keys = {
        record.match_key for record in db.query(ProspectRecord).join(Run, ProspectRecord.run_id == Run.id).filter(
            Run.campaign_id == run.campaign_id,
            Run.id != run.id,
            Run.created_at < run.created_at,
            Run.status == "COMPLETED",
            ProspectRecord.status == "MAILED",
            ProspectRecord.match_key.is_not(None),
        ).all()
    }
    survivors: dict[str, tuple[dict, int]] = {}
    for index, (row, key) in enumerate(keyed):
        if key in historical_keys:
            continue
        completeness = sum(bool(str(row.get(field) or "").strip()) for field in ("first_name", "last_name", "address_1", "city", "state", "zip", "dob"))
        if key not in survivors or completeness > survivors[key][1]:
            survivors[key] = (row, completeness)
    duplicate_records = len(keyed) - len(survivors)

    target_states = {str(state).strip().upper() for state in (run.campaign_target_states_json or campaign.target_states_json or [])}
    eligible = []
    for key, (row, _) in survivors.items():
        reasons = find_suppression_reasons(db, row, partner_id=run.partner_id, reference_version_ids=run.reference_version_ids or {}, product_code=run.product_code or campaign.product_code)
        if target_states and str(row.get("state") or "").strip().upper() not in target_states:
            reasons.append("SUPP_CAMPAIGN_STATE_OUTSIDE_TARGET")
        if not reasons:
            eligible.append((row, key))
    suppressed_records = len(survivors) - len(eligible)
    control_pct = max(0.0, min(100.0, float(campaign.control_group_pct or 0)))
    mailing_candidates = [row for row, key in eligible if not control_pct or int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16) % 10_000 >= round(control_pct * 100)]
    selected = min(len(mailing_candidates), campaign.max_mail_quantity)
    return {
        "total_records": total,
        "valid_records": valid,
        "rejected_records": total - valid,
        "duplicate_records": duplicate_records,
        "suppressed_records": suppressed_records,
        "selected_records": selected,
        "cass_rejected_records": cass_rejected,
        "cass_passed_records": len(cass_passed),
        "metrics_available": True,
    }


def _tolerance_results(counts: dict, tolerances: list[SandboxTolerance]) -> list[dict]:
    denominators = {
        "VALIDATION": counts["total_records"],
        "CASS": counts["valid_records"],
        "DEDUPLICATION": counts["cass_passed_records"],
        "SUPPRESSION": max(counts["cass_passed_records"] - counts["duplicate_records"], 0),
    }
    rejected = {
        "VALIDATION": counts["rejected_records"],
        "CASS": counts["cass_rejected_records"],
        "DEDUPLICATION": counts["duplicate_records"],
        "SUPPRESSION": counts["suppressed_records"],
    }
    results = []
    for item in tolerances:
        denominator = denominators.get(item.step_name, 0)
        rate = (rejected.get(item.step_name, 0) / denominator * 100) if denominator else 0.0
        results.append({"step_name": item.step_name, "metric_name": item.metric_name, "observed_pct": round(rate, 4), "warn_threshold_pct": item.warn_threshold_pct, "stop_threshold_pct": item.stop_threshold_pct, "status": "STOP" if rate > item.stop_threshold_pct else ("WARN" if rate > item.warn_threshold_pct else "OK")})
    return results


def _result(run: Run, ruleset: RulesetVersion | None, references: list[ReferenceVersion], tolerances: list[dict], original: dict) -> dict:
    return {
        "run_id": run.id,
        "partner_id": run.partner_id,
        "status": run.status,
        "raw_file_name": run.raw_file_name,
        "ruleset": _ruleset_payload(ruleset),
        "reference_versions": [{"id": item.id, "type": item.ref_type, "version": item.version_number, "status": item.status} for item in references],
        "tolerances": tolerances,
        "original": original,
    }


@router.get("/runs")
def list_sandbox_runs(user: User = Depends(require_roles("ANALYST", "ADMIN", "DATA_OPS")), db: Session = Depends(get_db)) -> list[dict]:
    query = db.query(Run).order_by(Run.created_at.desc())
    allowed = get_accessible_partner_ids(user)
    if allowed is not None:
        query = query.filter(Run.partner_id.in_(allowed)) if allowed else query.filter(Run.id == "__none__")
    return [{"run_id": run.id, "partner_id": run.partner_id, "campaign_id": run.campaign_id, "status": run.status, "created_at": run.created_at.isoformat(), "raw_file_name": run.raw_file_name, "raw_input_available": bool(run.raw_file_uri)} for run in query.all()]


@router.get("/runs/{run_id}")
def get_sandbox_run(run_id: str, user: User = Depends(require_roles("ANALYST", "ADMIN", "DATA_OPS")), db: Session = Depends(get_db)) -> dict:
    run = _scope_run(db, user, run_id)
    ruleset = db.query(RulesetVersion).filter(RulesetVersion.id == run.ruleset_version_id).first()
    references = []
    for value in (run.reference_version_ids or {}).values() if isinstance(run.reference_version_ids, dict) else []:
        item = _reference_version_by_saved_id(db, value)
        if item:
            references.append(item)
    tolerance_rows = db.query(ToleranceRule).filter(ToleranceRule.ruleset_version_id == run.ruleset_version_id, (ToleranceRule.partner_id == run.partner_id) | (ToleranceRule.partner_id.is_(None))).order_by(ToleranceRule.id).all()
    applicable = {}
    for item in sorted(tolerance_rows, key=lambda rule: rule.partner_id is not None):
        applicable[(item.step_name, item.metric_name)] = item
    tolerances = [{"step_name": item.step_name, "metric_name": item.metric_name, "warn_threshold_pct": item.warn_threshold_pct, "stop_threshold_pct": item.stop_threshold_pct} for item in applicable.values()]
    original = _original_summary(db, run.id)
    return _result(run, ruleset, references, tolerances, original)


@router.post("/simulate", status_code=status.HTTP_201_CREATED)
def simulate_sandbox(payload: SandboxSimulationRequest, user: User = Depends(require_roles("ANALYST", "ADMIN", "DATA_OPS")), db: Session = Depends(get_db)) -> dict:
    run = _scope_run(db, user, payload.run_id)
    try:
        frame = _read_input(run.raw_file_uri, run.raw_file_name)
    except (FileNotFoundError, OSError) as exc:
        raise HTTPException(status_code=400, detail="Historical run has no accessible stored raw input") from exc
    if run.layout_version_id:
        layout = db.query(PartnerLayout).filter(PartnerLayout.id == run.layout_version_id).first()
        if not layout:
            raise HTTPException(status_code=409, detail="Historical run layout version is unavailable")
        source_columns = {column.casefold(): column for column in frame.columns}
        frame = frame.rename({source_columns[source.casefold()]: target for source, target in layout.column_map_json.items() if source.casefold() in source_columns and source_columns[source.casefold()] != target})
    original = _original_summary(db, run.id, frame.height)
    try:
        simulated = _simulate(db, run, payload, frame)
        tolerance_results = _tolerance_results(simulated, payload.tolerances)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    differences = {metric: simulated[metric] - original[metric] for metric in METRICS}
    draft = {"validation_rules": payload.validation_rules, "hygiene_rules": payload.hygiene_rules, "match_key_config": payload.match_key_config, "scoring_config": payload.scoring_config}
    item = SandboxSimulation(run_id=run.id, created_by=user.id, draft_rules_json=draft, draft_tolerances_json=[row.model_dump() for row in payload.tolerances], original_result_json=original, simulated_result_json=simulated)
    db.add(item)
    db.flush()
    log_audit(db, user_id=user.id, action="SANDBOX_SIMULATED", entity_type="SANDBOX_SIMULATION", entity_id=item.id, new_value={"run_id": run.id, "ruleset_version_id": run.ruleset_version_id, "reference_version_ids": run.reference_version_ids or {}})
    db.commit()
    return {"simulation_id": item.id, "run_id": run.id, "original": original, "simulated": simulated, "differences": differences, "tolerance_results": tolerance_results, "draft_configuration": {**draft, "tolerances": [row.model_dump() for row in payload.tolerances]}, "is_production_data_changed": False}
