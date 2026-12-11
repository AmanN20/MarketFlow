"""Asynchronous, checkpointed execution of the MarketFlow processing line."""

from __future__ import annotations

from datetime import datetime, timezone
from datetime import date
import hashlib
import io
import json
import re
import time

import polars as pl
from openpyxl import load_workbook

from app.db.models import (
    Campaign,
    Partner,
    PartnerLayout,
    ProspectRecord,
    RecordLineage,
    ReferenceVersion,
    RulesetVersion,
    Run,
    RunStepMetric,
)
from app.db.session import SessionLocal
from app.core.logging import logger
from app.services.cass import process_cass_records
from app.services.deduplication import deduplicate_run
from app.services.hygiene import standardize_records
from app.services.match_key import generate_match_key
from app.services.ncoa import process_ncoa_records
from app.services.notifications import notify_run_event
from app.services.storage import storage_client
from app.services.suppression import suppress_run
from app.services.tolerance import evaluate_run_tolerances
from app.services.validation import persist_validation_result, validate_records


PIPELINE_STEPS = (
    "INTAKE",
    "VALIDATION",
    "HYGIENE",
    "CASS",
    "NCOA",
    "MATCH_KEY",
    "DEDUPLICATION",
    "SUPPRESSION",
    "SELECTION",
    "OUTPUT",
)

# These are the standard mailing attributes retained by ProspectRecord.  Pipeline
# control fields (status, match key, score, decile, and record id) stay in the
# run report and lineage rather than being delivered to the mailing house.
MAIL_OUTPUT_FIELDS = (
    "first_name",
    "last_name",
    "address_1",
    "city",
    "state",
    "zip",
    "dob",
    "last_mailed_date",
    "key_code",
)

REJECT_OUTPUT_FIELDS = MAIL_OUTPUT_FIELDS + ("rejected_step", "reason_code", "reason_codes")


def _checkpoint(db, run: Run, step: str, *, counts: dict, started: float) -> None:
    payload = {
        "run_id": run.id,
        "step_name": step,
        "counts": counts,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    uri = storage_client.put_bytes(
        f"runs/{run.id}/checkpoints/{step.lower()}.json", json.dumps(payload).encode()
    )
    metric = (
        db.query(RunStepMetric)
        .filter(RunStepMetric.run_id == run.id, RunStepMetric.step_name == step)
        .order_by(RunStepMetric.id.desc())
        .first()
    )
    if metric is None:
        metric = RunStepMetric(
            run_id=run.id,
            step_name=step,
            in_count=counts.get("in_count", 0),
            passed_count=counts.get("passed_count", 0),
            changed_count=counts.get("changed_count", 0),
            rejected_count=counts.get("rejected_count", 0),
        )
        db.add(metric)
    metric.checkpoint_uri = uri
    metric.duration_ms = int((time.monotonic() - started) * 1000)
    run.current_step = step
    db.flush()
    evaluate_run_tolerances(db, run_id=run.id)
    if metric.tolerance_status == "WARN":
        notify_run_event(db, run, "TOLERANCE_WARNING", step_name=step)
    if run.status == "NEEDS_REVIEW":
        notify_run_event(db, run, "NEEDS_REVIEW", step_name=run.current_step)
    db.flush()


def _is_checkpointed(db, run_id: str, step: str) -> bool:
    return (
        db.query(RunStepMetric)
        .filter(
            RunStepMetric.run_id == run_id,
            RunStepMetric.step_name == step,
            RunStepMetric.checkpoint_uri.is_not(None),
        )
        .first()
        is not None
    )


def _load_input(run: Run, layout: PartnerLayout) -> list[dict]:
    data = storage_client.get_bytes(run.raw_file_uri)
    if run.raw_file_name.lower().endswith(".csv"):
        frame = pl.read_csv(io.BytesIO(data), infer_schema_length=0)
    else:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows = list(workbook.active.values)
        frame = (
            pl.DataFrame(rows[1:], schema=[str(value) for value in rows[0]])
            if rows
            else pl.DataFrame()
        )
    mapping = layout.column_map_json if layout else {}
    source_names = {column.casefold(): column for column in frame.columns}
    return [
        {standard: row.get(source_names.get(source.casefold(), source)) for source, standard in mapping.items()}
        for row in frame.to_dicts()
    ]


def _passed_records(db, run_id: str) -> list[ProspectRecord]:
    return (
        db.query(ProspectRecord)
        .filter(ProspectRecord.run_id == run_id, ProspectRecord.status == "PASSED")
        .order_by(ProspectRecord.raw_row_num)
        .all()
    )


def _record_dict(record: ProspectRecord) -> dict:
    return {
        "first_name": record.first_name,
        "last_name": record.last_name,
        "address_1": record.address_1,
        "city": record.city,
        "state": record.state,
        "zip": record.zip_code,
        "dob": record.dob,
        "last_mailed_date": record.last_mailed_date,
    }


def _update_record(record: ProspectRecord, values: dict) -> None:
    for field in (
        "first_name",
        "last_name",
        "address_1",
        "city",
        "state",
        "zip",
        "zip_code",
        "dob",
        "last_mailed_date",
    ):
        if field == "zip":
            if "zip" in values:
                record.zip_code = str(values["zip"])
        elif hasattr(record, field) and field in values:
            setattr(record, field, values[field])
    if "zip_code" in values:
        record.zip_code = str(values["zip_code"])


def _lineage(
    db,
    record: ProspectRecord,
    step: str,
    before: dict,
    after: dict,
    *,
    status: str = "PASSED",
    reason: str | None = None,
) -> None:
    db.add(
        RecordLineage(
            record_id=record.id,
            run_id=record.run_id,
            step_name=step,
            status=status,
            reason_code=reason,
            reason_codes_json=[reason] if reason else [],
            before_snapshot_json=before,
            after_snapshot_json=after,
        )
    )


def _key_code(campaign: Campaign, partner: Partner, decile: int) -> str:
    """Build the stable campaign/partner/segment code printed in the mail file."""

    def token(value: str) -> str:
        normalized = re.sub(r"[^A-Za-z0-9]+", "_", value.strip()).strip("_")
        return normalized.upper() or "UNKNOWN"

    campaign_token = token(campaign.product_code or campaign.name)
    partner_token = token(partner.code or partner.name)
    return f"{campaign_token}_{partner_token}_{decile}"


def _run_selection(db, run: Run, campaign: Campaign, ruleset: RulesetVersion) -> dict:
    records = _passed_records(db, run.id)
    partner = db.query(Partner).filter(Partner.id == run.partner_id).first()
    if partner is None:
        raise ValueError("Partner is unavailable for key-code assignment")
    config = ruleset.scoring_config_json or {}
    preferred_states = {str(value).upper() for value in config.get("preferred_states", [])}
    state_boost = float(config.get("state_boost", 0))
    age_bands = config.get("age_bands", [])
    partner_boosts = config.get("partner_boosts", {})
    partner_boost = float(partner_boosts.get(str(run.partner_id), partner_boosts.get(str(run.partner_id), 0)))
    try:
        scoring_date = date.fromisoformat((campaign.drop_date or "")[:10])
    except ValueError:
        scoring_date = datetime.now(timezone.utc).date()

    def age_for(record: ProspectRecord) -> int | None:
        if not record.dob:
            return None
        try:
            birth_date = date.fromisoformat(str(record.dob)[:10])
        except ValueError:
            return None
        return scoring_date.year - birth_date.year - (
            (scoring_date.month, scoring_date.day) < (birth_date.month, birth_date.day)
        )

    def control_group(record: ProspectRecord) -> bool:
        percentage = max(0.0, min(100.0, float(campaign.control_group_pct or 0)))
        if percentage <= 0:
            return False
        stable_key = record.match_key or record.id
        bucket = int(hashlib.sha256(stable_key.encode("utf-8")).hexdigest()[:8], 16) % 10_000
        return bucket < round(percentage * 100)

    for record in records:
        segments: list[str] = []
        score = 0.0
        state = (record.state or "").upper()
        if state in preferred_states:
            score += state_boost
            segments.append(f"STATE_{state}")
        score += partner_boost
        if partner_boost:
            segments.append(f"PARTNER_{run.partner_id}")
        age = age_for(record)
        for band in age_bands:
            minimum = band.get("min_age")
            maximum = band.get("max_age")
            if age is not None and minimum <= age <= maximum:
                score += float(band.get("score", 0))
                segments.append(str(band.get("name", f"AGE_{minimum}_{maximum}")))
                break
        record.propensity_score = score
        record._selection_segments = segments
    ranked = sorted(records, key=lambda item: (item.propensity_score or 0, item.id), reverse=True)
    mailed_count = control_count = over_cap_count = 0
    for index, record in enumerate(ranked):
        record.decile = min((index * 10 // max(len(ranked), 1)) + 1, 10)
        if control_group(record):
            record.status = "CONTROL_GROUP"
            record.key_code = None
            record.reason_code = "SELECTION_CONTROL_GROUP"
            record.reason_codes_json = [record.reason_code]
            control_count += 1
            lineage_status = "CONTROL_GROUP"
            lineage_reason = record.reason_code
        elif mailed_count < campaign.max_mail_quantity:
            record.status = "MAILED"
            record.key_code = _key_code(campaign, partner, record.decile)
            record.reason_code = None
            record.reason_codes_json = []
            mailed_count += 1
            lineage_status = "PASSED"
            lineage_reason = None
        else:
            record.status = "OVER_CAP"
            record.key_code = None
            record.reason_code = "SELECTION_OVER_CAP"
            record.reason_codes_json = [record.reason_code]
            over_cap_count += 1
            lineage_status = "REJECTED"
            lineage_reason = record.reason_code
        record.final_step = "SELECTION"
        _lineage(
            db,
            record,
            "SELECTION",
            {"status": "PASSED"},
            {
                "status": record.status,
                "propensity_score": record.propensity_score,
                "decile": record.decile,
                "key_code": record.key_code,
                "segments": getattr(record, "_selection_segments", []),
            },
            status=lineage_status,
            reason=lineage_reason,
        )
    return {
        "in_count": len(records),
        "passed_count": mailed_count,
        "changed_count": len(records),
        "rejected_count": over_cap_count,
        "control_group_count": control_count,
    }


def _write_outputs(db, run: Run) -> dict:
    records = (
        db.query(ProspectRecord)
        .filter(ProspectRecord.run_id == run.id)
        .order_by(ProspectRecord.raw_row_num)
        .all()
    )
    def mailing_fields(record: ProspectRecord) -> dict:
        return {
            "first_name": record.first_name,
            "last_name": record.last_name,
            "address_1": record.address_1,
            "city": record.city,
            "state": record.state,
            "zip": record.zip_code,
            "dob": record.dob,
            "last_mailed_date": record.last_mailed_date,
            "key_code": record.key_code,
        }

    mail_rows = [mailing_fields(record) for record in records if record.status == "MAILED"]
    reject_rows = []
    for record in records:
        if record.status == "MAILED":
            continue
        reason_codes = [str(code) for code in (record.reason_codes_json or []) if code]
        reason_code = record.reason_code or (reason_codes[0] if reason_codes else None)
        if not reason_code:
            reason_code = {
                "OVER_CAP": "SELECTION_OVER_CAP",
            }.get(record.status, f"{record.final_step}_REJECTED")
        reject_rows.append({
            **mailing_fields(record),
            "rejected_step": record.final_step,
            "reason_code": reason_code,
            "reason_codes": ";".join(reason_codes or [reason_code]),
        })

    def write_csv(rows: list[dict], fields: tuple[str, ...]) -> str:
        # Supplying a schema keeps empty output files useful and predictable.
        return pl.DataFrame(rows, schema={field: pl.String for field in fields}).write_csv()

    mail = write_csv(mail_rows, MAIL_OUTPUT_FIELDS)
    rejects = write_csv(reject_rows, REJECT_OUTPUT_FIELDS)
    run.mail_file_uri = storage_client.put_bytes(f"runs/{run.id}/mail.csv", mail.encode())
    run.rejects_file_uri = storage_client.put_bytes(f"runs/{run.id}/rejects.csv", rejects.encode())
    return {
        "in_count": len(records),
        "passed_count": len(mail_rows),
        "changed_count": 0,
        "rejected_count": len(reject_rows),
    }


def execute_pipeline(run_id: str) -> dict:
    db = SessionLocal()
    try:
        run = db.query(Run).filter(Run.id == run_id).first()
        if run is None:
            return {"run_id": run_id, "status": "MISSING"}
        if run.status in {"COMPLETED", "REJECTED_BY_USER", "REJECTED_INTAKE"}:
            return {"run_id": run.id, "status": run.status}
        ruleset = (
            db.query(RulesetVersion).filter(RulesetVersion.id == run.ruleset_version_id).first()
        )
        campaign = db.query(Campaign).filter(Campaign.id == run.campaign_id).first()
        layout = db.query(PartnerLayout).filter(PartnerLayout.id == run.layout_version_id).first() if run.layout_version_id else (
            db.query(PartnerLayout)
            .filter(PartnerLayout.partner_id == run.partner_id, PartnerLayout.is_active.is_(True))
            .order_by(PartnerLayout.version.desc())
            .first()
        )
        if not ruleset or not campaign or not layout:
            raise ValueError("Run configuration is unavailable")
        run.status = "RUNNING"
        run.started_at = run.started_at or datetime.now(timezone.utc)
        run.failure_reason = None
        db.commit()
        logger.info("pipeline_run_started", run_id=run.id, partner_id=run.partner_id, current_step=run.current_step)

        if not _is_checkpointed(db, run.id, "INTAKE"):
            started = time.monotonic()
            rows = _load_input(run, layout)
            _checkpoint(
                db,
                run,
                "INTAKE",
                counts={
                    "in_count": len(rows),
                    "passed_count": len(rows),
                    "changed_count": 0,
                    "rejected_count": 0,
                },
                started=started,
            )
            db.commit()
        if run.status == "NEEDS_REVIEW":
            return {"run_id": run.id, "status": run.status, "current_step": run.current_step}
        if not _is_checkpointed(db, run.id, "VALIDATION"):
            started = time.monotonic()
            rows = _load_input(run, layout)
            results = validate_records(rows, ruleset.validation_rules_json or {})
            [
                persist_validation_result(
                    db,
                    run_id=run.id,
                    partner_id=run.partner_id,
                    raw_row_num=index + 1,
                    record=row,
                    result=result,
                )
                for index, (row, result) in enumerate(zip(rows, results))
            ]
            _checkpoint(
                db,
                run,
                "VALIDATION",
                counts={
                    "in_count": len(results),
                    "passed_count": sum(result.passed for result in results),
                    "changed_count": 0,
                    "rejected_count": sum(not result.passed for result in results),
                },
                started=started,
            )
            db.commit()
        if run.status == "NEEDS_REVIEW":
            return {"run_id": run.id, "status": run.status, "current_step": run.current_step}
        if not _is_checkpointed(db, run.id, "HYGIENE"):
            started = time.monotonic()
            records = _passed_records(db, run.id)
            results = standardize_records(
                [_record_dict(record) for record in records], ruleset.hygiene_rules_json or {}
            )
            changed = 0
            for record, result in zip(records, results):
                before = _record_dict(record)
                _update_record(record, result.standardized_record)
                changed += bool(result.changed_fields)
                _lineage(db, record, "HYGIENE", before, result.standardized_record)
            _checkpoint(
                db,
                run,
                "HYGIENE",
                counts={
                    "in_count": len(records),
                    "passed_count": len(records),
                    "changed_count": changed,
                    "rejected_count": 0,
                },
                started=started,
            )
            db.commit()
        if run.status == "NEEDS_REVIEW":
            return {"run_id": run.id, "status": run.status, "current_step": run.current_step}
        if not _is_checkpointed(db, run.id, "CASS"):
            started = time.monotonic()
            records = _passed_records(db, run.id)
            version_id = int((run.reference_version_ids or {}).get("CASS", 0))
            reference_version = (
                db.query(ReferenceVersion).filter(ReferenceVersion.id == version_id).first()
            )
            reference = (
                pl.read_parquet(io.BytesIO(storage_client.get_bytes(reference_version.storage_uri)))
                if reference_version and reference_version.storage_uri.endswith(".parquet")
                else pl.read_csv(
                    io.BytesIO(storage_client.get_bytes(reference_version.storage_uri)),
                    infer_schema_length=100,
                )
                if reference_version
                else pl.DataFrame()
            )
            results = process_cass_records(
                [_record_dict(record) for record in records],
                reference,
                reference_version_id=version_id,
            )
            rejected = 0
            changed = 0
            for record, result in zip(records, results):
                before = _record_dict(record)
                _update_record(record, result.processed_record)
                changed += result.changed
                if result.dpv_status == "NOT_DELIVERABLE":
                    record.status = "FAILED_CASS"
                    record.final_step = "CASS"
                    record.reason_code = result.reason_code
                    record.reason_codes_json = [result.reason_code] if result.reason_code else []
                    rejected += 1
                _lineage(
                    db,
                    record,
                    "CASS",
                    before,
                    result.processed_record,
                    status=record.status,
                    reason=result.reason_code,
                )
            _checkpoint(
                db,
                run,
                "CASS",
                counts={
                    "in_count": len(records),
                    "passed_count": len(records) - rejected,
                    "changed_count": changed,
                    "rejected_count": rejected,
                },
                started=started,
            )
            db.commit()
        if run.status == "NEEDS_REVIEW":
            return {"run_id": run.id, "status": run.status, "current_step": run.current_step}
        if not _is_checkpointed(db, run.id, "NCOA"):
            started = time.monotonic()
            records = _passed_records(db, run.id)
            version_id = int((run.reference_version_ids or {}).get("NCOA", 0))
            reference_version = (
                db.query(ReferenceVersion).filter(ReferenceVersion.id == version_id).first()
            )
            reference = (
                pl.read_parquet(io.BytesIO(storage_client.get_bytes(reference_version.storage_uri)))
                if reference_version and reference_version.storage_uri.endswith(".parquet")
                else pl.read_csv(
                    io.BytesIO(storage_client.get_bytes(reference_version.storage_uri)),
                    infer_schema_length=100,
                )
                if reference_version
                else pl.DataFrame()
            )
            results = process_ncoa_records(
                [_record_dict(record) for record in records],
                reference,
                reference_version_id=version_id,
            )
            changed = 0
            for record, result in zip(records, results):
                before = _record_dict(record)
                _update_record(record, result.processed_record)
                changed += result.changed
                _lineage(
                    db, record, "NCOA", before, result.processed_record, reason=result.reason_code
                )
            _checkpoint(
                db,
                run,
                "NCOA",
                counts={
                    "in_count": len(records),
                    "passed_count": len(records),
                    "changed_count": changed,
                    "rejected_count": 0,
                },
                started=started,
            )
            db.commit()
        if run.status == "NEEDS_REVIEW":
            return {"run_id": run.id, "status": run.status, "current_step": run.current_step}
        if not _is_checkpointed(db, run.id, "MATCH_KEY"):
            started = time.monotonic()
            records = _passed_records(db, run.id)
            changed = 0
            for record in records:
                result = generate_match_key(
                    _record_dict(record), ruleset.match_key_config_json or {}
                )
                before = record.match_key
                record.match_key = result.match_key
                changed += before != result.match_key
                _lineage(
                    db, record, "MATCH_KEY", {"match_key": before}, {"match_key": result.match_key}
                )
            _checkpoint(
                db,
                run,
                "MATCH_KEY",
                counts={
                    "in_count": len(records),
                    "passed_count": len(records),
                    "changed_count": changed,
                    "rejected_count": 0,
                },
                started=started,
            )
            db.commit()
        if run.status == "NEEDS_REVIEW":
            return {"run_id": run.id, "status": run.status, "current_step": run.current_step}
        if not _is_checkpointed(db, run.id, "DEDUPLICATION"):
            started = time.monotonic()
            summary = deduplicate_run(
                db, run_id=run.id, match_key_config=ruleset.match_key_config_json or {}
            )
            _checkpoint(
                db,
                run,
                "DEDUPLICATION",
                counts={
                    "in_count": summary.in_count,
                    "passed_count": summary.survivor_count,
                    "changed_count": 0,
                    "rejected_count": summary.duplicate_count,
                },
                started=started,
            )
            db.commit()
        if run.status == "NEEDS_REVIEW":
            return {"run_id": run.id, "status": run.status, "current_step": run.current_step}
        if not _is_checkpointed(db, run.id, "SUPPRESSION"):
            started = time.monotonic()
            summary = suppress_run(db, run_id=run.id, partner_id=run.partner_id)
            _checkpoint(
                db,
                run,
                "SUPPRESSION",
                counts={
                    "in_count": summary.in_count,
                    "passed_count": summary.passed_count,
                    "changed_count": 0,
                    "rejected_count": summary.suppressed_count,
                },
                started=started,
            )
            db.commit()
        if run.status == "NEEDS_REVIEW":
            return {"run_id": run.id, "status": run.status, "current_step": run.current_step}
        if not _is_checkpointed(db, run.id, "SELECTION"):
            started = time.monotonic()
            counts = _run_selection(db, run, campaign, ruleset)
            _checkpoint(db, run, "SELECTION", counts=counts, started=started)
            db.commit()
        if run.status == "NEEDS_REVIEW":
            return {"run_id": run.id, "status": run.status, "current_step": run.current_step}
        if not _is_checkpointed(db, run.id, "OUTPUT"):
            started = time.monotonic()
            counts = _write_outputs(db, run)
            _checkpoint(db, run, "OUTPUT", counts=counts, started=started)
            run.status = "COMPLETED"
            run.completed_at = datetime.now(timezone.utc)
            db.commit()
            notify_run_event(db, run, "RUN_COMPLETED")
            db.commit()
            logger.info("pipeline_run_completed", run_id=run.id, partner_id=run.partner_id, current_step=run.current_step)
        return {"run_id": run.id, "status": run.status, "current_step": run.current_step}
    except Exception as exc:
        db.rollback()
        run = db.query(Run).filter(Run.id == run_id).first()
        if run:
            run.status = "FAILED"
            run.failure_reason = str(exc)[:2000]
            db.commit()
            notify_run_event(db, run, "RUN_FAILED")
            db.commit()
            logger.error("pipeline_run_failed", run_id=run.id, partner_id=run.partner_id, current_step=run.current_step, error=type(exc).__name__)
        raise
    finally:
        db.close()
