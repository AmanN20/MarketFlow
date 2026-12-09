"""Non-destructive rules sandbox for historical pipeline runs."""

from __future__ import annotations

import io
from collections import Counter
from pathlib import PurePath

import polars as pl
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, get_accessible_partner_ids, require_roles
from app.db.models import (
    Campaign,
    DeceasedRecord,
    DoNotMailRecord,
    InactiveBankCustomer,
    Policyholder,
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

router = APIRouter(prefix="/api/v1/sandbox", tags=["Rules Sandbox"])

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
    path = storage_client.resolve_local_path(uri)
    data = path.read_bytes()
    extension = PurePath(filename or str(path)).suffix.lower()
    if extension == ".parquet":
        return pl.read_parquet(io.BytesIO(data))
    if extension in {".xlsx", ".xls"}:
        import openpyxl

        workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows = list(workbook.active.values)
        return pl.DataFrame(rows[1:], schema=[str(value) for value in rows[0]]) if rows else pl.DataFrame()
    return pl.read_csv(io.BytesIO(data), infer_schema_length=100)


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
        keys.update(row.match_key for row in db.query(model.match_key).filter(model.reference_version_id.in_(reference_ids), model.is_active.is_(True)).all())
    return keys


def _simulate(db: Session, run: Run, rules: SandboxSimulationRequest, frame: pl.DataFrame) -> dict:
    validation = rules.validation_rules or {}
    required = validation.get("required_fields", [])
    rows = frame.to_dicts()
    total = len(rows)
    valid = 0
    for row in rows:
        valid += all(str(_field(row, field)).strip() for field in required) if required else total > 0
    valid_rows = [row for row in rows if (not required or all(str(_field(row, field)).strip() for field in required))]

    match_config = rules.match_key_config or {}
    match_fields = match_config.get("fields") or ["last_name", "address_1", "zip5"]
    keys = [_match_key(row, match_fields) for row in valid_rows]
    duplicate_records = sum(count - 1 for count in Counter(keys).values() if count > 1)
    unique_rows = [row for index, row in enumerate(valid_rows) if keys[index] and keys[index] not in set(keys[:index])]
    exclusion_keys = _historical_exclusion_keys(db, run)
    suppressed_records = sum(1 for row in unique_rows if _match_key(row, ["first_name", "last_name", "address_std", "zip5"]) in exclusion_keys or _match_key(row, ["first_name", "last_name", "address_1", "zip_code"]) in exclusion_keys)
    clean_count = max(len(unique_rows) - suppressed_records, 0)
    campaign = db.query(Campaign).filter(Campaign.id == run.campaign_id).first()
    selected = min(clean_count, campaign.max_mail_quantity) if campaign else clean_count
    return {
        "total_records": total,
        "valid_records": valid,
        "rejected_records": total - valid,
        "duplicate_records": duplicate_records,
        "suppressed_records": suppressed_records,
        "selected_records": selected,
        "metrics_available": True,
    }


def _tolerance_results(counts: dict, tolerances: list[SandboxTolerance]) -> list[dict]:
    denominators = {
        "VALIDATION": counts["total_records"],
        "DEDUPLICATION": counts["valid_records"],
        "SUPPRESSION": max(counts["valid_records"] - counts["duplicate_records"], 0),
    }
    rejected = {
        "VALIDATION": counts["rejected_records"],
        "DEDUPLICATION": counts["duplicate_records"],
        "SUPPRESSION": counts["suppressed_records"],
    }
    results = []
    for item in tolerances:
        denominator = denominators.get(item.step_name, 0)
        rate = (rejected.get(item.step_name, 0) / denominator * 100) if denominator else 0.0
        results.append({"step_name": item.step_name, "metric_name": item.metric_name, "observed_pct": round(rate, 4), "warn_threshold_pct": item.warn_threshold_pct, "stop_threshold_pct": item.stop_threshold_pct, "status": "STOP" if rate >= item.stop_threshold_pct else ("WARN" if rate >= item.warn_threshold_pct else "OK")})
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
def list_sandbox_runs(user: User = Depends(require_roles("ANALYST", "ADMIN")), db: Session = Depends(get_db)) -> list[dict]:
    query = db.query(Run).order_by(Run.created_at.desc())
    allowed = get_accessible_partner_ids(user)
    if allowed is not None:
        query = query.filter(Run.partner_id.in_(allowed)) if allowed else query.filter(Run.id == "__none__")
    return [{"run_id": run.id, "partner_id": run.partner_id, "campaign_id": run.campaign_id, "status": run.status, "created_at": run.created_at.isoformat(), "raw_file_name": run.raw_file_name, "raw_input_available": bool(run.raw_file_uri)} for run in query.all()]


@router.get("/runs/{run_id}")
def get_sandbox_run(run_id: str, user: User = Depends(require_roles("ANALYST", "ADMIN")), db: Session = Depends(get_db)) -> dict:
    run = _scope_run(db, user, run_id)
    ruleset = db.query(RulesetVersion).filter(RulesetVersion.id == run.ruleset_version_id).first()
    references = []
    for value in (run.reference_version_ids or {}).values() if isinstance(run.reference_version_ids, dict) else []:
        item = db.query(ReferenceVersion).filter(ReferenceVersion.id == value).first()
        if item:
            references.append(item)
    tolerance_rows = db.query(ToleranceRule).filter(ToleranceRule.ruleset_version_id == run.ruleset_version_id, (ToleranceRule.partner_id == run.partner_id) | (ToleranceRule.partner_id.is_(None))).all()
    tolerances = [{"step_name": item.step_name, "metric_name": item.metric_name, "warn_threshold_pct": item.warn_threshold_pct, "stop_threshold_pct": item.stop_threshold_pct} for item in tolerance_rows]
    original = _original_summary(db, run.id)
    return _result(run, ruleset, references, tolerances, original)


@router.post("/simulate", status_code=status.HTTP_201_CREATED)
def simulate_sandbox(payload: SandboxSimulationRequest, user: User = Depends(require_roles("ANALYST", "ADMIN")), db: Session = Depends(get_db)) -> dict:
    run = _scope_run(db, user, payload.run_id)
    try:
        frame = _read_input(run.raw_file_uri, run.raw_file_name)
    except (FileNotFoundError, OSError) as exc:
        raise HTTPException(status_code=400, detail="Historical run has no accessible stored raw input") from exc
    ruleset = db.query(RulesetVersion).filter(RulesetVersion.id == run.ruleset_version_id).first()
    original = _original_summary(db, run.id, frame.height)
    simulated = _simulate(db, run, payload, frame)
    tolerance_results = _tolerance_results(simulated, payload.tolerances)
    differences = {metric: simulated[metric] - original[metric] for metric in METRICS}
    draft = {"validation_rules": payload.validation_rules, "hygiene_rules": payload.hygiene_rules, "match_key_config": payload.match_key_config, "scoring_config": payload.scoring_config}
    item = SandboxSimulation(run_id=run.id, created_by=user.id, draft_rules_json=draft, draft_tolerances_json=[row.model_dump() for row in payload.tolerances], original_result_json=original, simulated_result_json=simulated)
    db.add(item)
    db.flush()
    log_audit(db, user_id=user.id, action="SANDBOX_SIMULATED", entity_type="SANDBOX_SIMULATION", entity_id=item.id, new_value={"run_id": run.id, "ruleset_version_id": run.ruleset_version_id, "reference_version_ids": run.reference_version_ids or {}})
    db.commit()
    return {"simulation_id": item.id, "run_id": run.id, "original": original, "simulated": simulated, "differences": differences, "tolerance_results": tolerance_results, "draft_configuration": {**draft, "tolerances": [row.model_dump() for row in payload.tolerances]}, "is_production_data_changed": False}
