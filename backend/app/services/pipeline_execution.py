"""Asynchronous, checkpointed execution of the MarketFlow processing line."""

from __future__ import annotations

from datetime import datetime, timezone
from datetime import date
import calendar
import csv
import hashlib
import io
import json
import re
import time
from types import SimpleNamespace

import polars as pl
from openpyxl import load_workbook

from app.db.models import (
    ClientInstructions,
    CustomWidgetDefinition,
    RunInstructions,
    SeedAddressFile,
    MemberPopulation,
    Campaign,
    Partner,
    PartnerLayout,
    PipelineVersion,
    Policyholder,
    RunPipeline,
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
from app.services.suppression import suppress_client_records, suppress_run
from app.services.pipelines import skipped_steps, stage_settings
from app.services.pipeline_stages import DEFAULT_STEPS, ordered_steps
from app.services.tolerance import evaluate_run_tolerances
from app.services.rulesets import published_ruleset_section_for
from app.services.phase_rules import triggered_rules
from app.services.validation import ValidationResult, persist_validation_result, validate_records
from app.services.custom_widgets import CustomWidgetValidationError, run_widget as run_custom_widget
from app.services.file_intake import policy_for, read_csv
from app.services.widget_library import bound_widgets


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


def _read_member_holdings_s3(key: str) -> list[dict[str, str]]:
    data = storage_client.get_bytes(key)
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    required = {"member_id", "product_code", "first_name", "last_name", "address_1", "city", "state", "zip"}
    headers = reader.fieldnames or []
    if len(headers) != len(set(headers)) or not required.issubset(headers):
        raise ValueError("S3 member holdings CSV must include: " + ", ".join(sorted(required)))
    rows = []
    for row in reader:
        if None in row or any(not (row.get(field) or "").strip() for field in required):
            raise ValueError(f"S3 member holdings CSV has missing or extra values on row {reader.line_num}.")
        rows.append({name: (value or "").strip() for name, value in row.items()})
    if not rows:
        raise ValueError("S3 member holdings CSV contains no records.")
    return rows


def _checkpoint(db, run: Run, step: str, *, counts: dict, started: float, artifact_uri: str | None = None) -> None:
    payload = {
        "run_id": run.id,
        "step_name": step,
        "counts": counts,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    uri = artifact_uri or storage_client.put_bytes(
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


def _load_raw_input(run: Run, layout: PartnerLayout, policy=None) -> list[dict]:
    data = storage_client.get_bytes(run.raw_file_uri)
    if run.raw_file_name.lower().endswith(".csv"):
        if policy:
            headers, rows = read_csv(data, policy)
            names = {col.casefold(): col for col in headers}
            return [{target: row.get(names.get(source.casefold())) for source, target in layout.column_map_json.items()} for row in rows]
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


def _load_input(run: Run, layout: PartnerLayout, policy=None, db=None) -> list[dict]:
    metric = db.query(RunStepMetric).filter_by(run_id=run.id, step_name="FILE_STANDARDISATION").order_by(RunStepMetric.id.desc()).first() if db else None
    if metric and metric.checkpoint_uri:
        data = storage_client.get_bytes(metric.checkpoint_uri)
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        return [{(key or "").strip().lower(): value for key, value in row.items()} for row in reader]
    return _load_raw_input(run, layout, policy)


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
        "address_std": record.address_1,
        "address_2": record.address_2,
        "city": record.city,
        "state": record.state,
        "zip": record.zip_code,
        "zip5": (record.zip_code or "").split("-", 1)[0],
        "dob": record.dob,
        "last_mailed_date": record.last_mailed_date,
    }


def _update_record(record: ProspectRecord, values: dict) -> None:
    for field in (
        "first_name",
        "last_name",
        "address_1",
        "address_2",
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


def _run_selection(db, run: Run, campaign: Campaign, ruleset: RulesetVersion, *, seed_config=None) -> dict:
    records = _passed_records(db, run.id)
    cap = campaign.max_mail_quantity
    seeds = []
    if seed_config:
        seed_ids = {line.record_id for line in db.query(RecordLineage.record_id).filter_by(run_id=run.id, step_name="SEED_BUILD", status="PASSED")}
        seeds = [record for record in records if record.id in seed_ids]
        records = [record for record in records if record.id not in seed_ids]
        if seed_config["cap_mode"] == "inside":
            cap -= len(seeds)
    partner = db.query(Partner).filter(Partner.id == run.partner_id).first()
    if partner is None:
        raise ValueError("Partner is unavailable for key-code assignment")
    config = ruleset.scoring_config_json or {}
    preferred_states = {str(value).upper() for value in config.get("preferred_states", [])}
    state_boost = float(config.get("state_boost", 0))
    age_bands = config.get("age_bands", [])
    attribute_boosts = config.get("attribute_boosts", {})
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

    def stable_record_key(record: ProspectRecord) -> str:
        if record.match_key:
            return str(record.match_key).strip().upper()
        return "|".join(" ".join(str(value or "").upper().split()) for value in (
            record.first_name, record.last_name, record.address_1, record.address_2,
            record.city, record.state, (record.zip_code or "").split("-", 1)[0][:5], record.dob,
        ))

    def stable_hash(purpose: str, record: ProspectRecord) -> str:
        material = f"{purpose}:{campaign.id}:{stable_record_key(record)}"
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    def control_group(record: ProspectRecord) -> bool:
        percentage = max(0.0, min(100.0, float(campaign.control_group_pct or 0)))
        if percentage <= 0:
            return False
        bucket = int(stable_hash("control", record)[:8], 16) % 10_000
        return bucket < round(percentage * 100)

    for record in records:
        segments: list[str] = []
        score = 0.0
        state = (record.state or "").upper()
        if state in preferred_states:
            score += state_boost
            segments.append(f"STATE_{state}")
        values = {
            "state": state,
            "city": " ".join(str(record.city or "").upper().split()),
            "zip": str(record.zip_code or "").split("-", 1)[0].strip()[:5],
        }
        if isinstance(attribute_boosts, dict):
            for selector, points in attribute_boosts.items():
                if not isinstance(selector, str) or "=" not in selector:
                    continue
                field, target = (part.strip() for part in selector.split("=", 1))
                field = field.lower()
                if field not in values or not target:
                    continue
                current = values[field]
                compare_target = target.upper() if field != "zip" else target
                if current == compare_target:
                    try:
                        score += float(points)
                    except (TypeError, ValueError):
                        continue
                    segments.append(f"ATTRIBUTE_{field.upper()}")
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
    ranked = sorted(records, key=lambda item: (-(item.propensity_score or 0), stable_hash("rank", item)))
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
        elif mailed_count < cap:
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
    for record in seeds:
        record.status = "MAILED"
        record.final_step = "SELECTION"
        record.key_code = _key_code(campaign, partner, 0)
        _lineage(db, record, "SELECTION", {}, {"test_copy": True, "key_code": record.key_code})
    return {
        "in_count": len(records) + len(seeds),
        "passed_count": mailed_count + len(seeds),
        "changed_count": len(records),
        "rejected_count": over_cap_count,
        "control_group_count": control_count,
    }


def _write_outputs(db, run: Run, *, spoken_keys=False, media_link=False, seed_config=None) -> dict:
    records = (
        db.query(ProspectRecord)
        .filter(ProspectRecord.run_id == run.id)
        .order_by(ProspectRecord.raw_row_num)
        .all()
    )
    mail_rows = [_mailing_fields(record) for record in records if record.status == "MAILED"]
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
            **_mailing_fields(record),
            "rejected_step": record.final_step,
            "reason_code": reason_code,
            "reason_codes": ";".join(reason_codes or [reason_code]),
        })

    def write_csv(rows: list[dict], fields: tuple[str, ...]) -> str:
        # Supplying a schema keeps empty output files useful and predictable.
        return pl.DataFrame(rows, schema={field: pl.String for field in fields}).write_csv()

    mail_fields = MAIL_OUTPUT_FIELDS
    if spoken_keys:
        keys = {line.record_id: line.after_snapshot_json["spoken_key"] for line in db.query(RecordLineage)
                .filter_by(run_id=run.id, step_name="SPOKEN_KEY")}
        mail_rows = [{**_mailing_fields(record), "spoken_key": keys[record.id]} for record in records if record.status == "MAILED"]
        reject_rows = [{**row, "spoken_key": keys[record.id]} for row, record in zip(
            reject_rows, (record for record in records if record.status != "MAILED"))]
        mail_fields += ("spoken_key",)
        reject_fields = REJECT_OUTPUT_FIELDS + ("spoken_key",)
    else:
        reject_fields = REJECT_OUTPUT_FIELDS
    if media_link:
        media = {line.record_id: line.after_snapshot_json for line in db.query(RecordLineage)
                 .filter_by(run_id=run.id, step_name="MEDIA_LINK")}
        for row, record in zip(mail_rows, (r for r in records if r.status == "MAILED")):
            row.update(media[record.id])
        for row, record in zip(reject_rows, (r for r in records if r.status != "MAILED")):
            row.update(media[record.id])
        media_fields = tuple(dict.fromkeys(key for values in media.values() for key in values))
        mail_fields += media_fields
        reject_fields += media_fields
    if seed_config:
        seed_ids = {line.record_id for line in db.query(RecordLineage.record_id).filter_by(
            run_id=run.id, step_name="SEED_BUILD", status="PASSED")}
        customers, seeds = [], []
        for row, record in zip(mail_rows, (r for r in records if r.status == "MAILED")):
            (seeds if record.id in seed_ids else customers).append(row)
        interval = seed_config["interval"]
        mail_rows = []
        start = 0
        for seed in seeds:
            mail_rows.extend(customers[start:start + interval])
            mail_rows.append(seed)
            start += interval
        mail_rows.extend(customers[start:])
    mail = write_csv(mail_rows, mail_fields)
    rejects = write_csv(reject_rows, reject_fields)
    run.mail_file_uri = storage_client.put_bytes(f"runs/{run.id}/mail.csv", mail.encode())
    run.rejects_file_uri = storage_client.put_bytes(f"runs/{run.id}/rejects.csv", rejects.encode())
    return {
        "in_count": len(records),
        "passed_count": len(mail_rows),
        "changed_count": 0,
        "rejected_count": len(reject_rows),
    }


def _mailing_fields(record: ProspectRecord) -> dict:
    return {
        "first_name": record.first_name,
        "last_name": record.last_name,
        "address_1": " ".join(part for part in (record.address_1, record.address_2) if part),
        "city": record.city,
        "state": record.state,
        "zip": record.zip_code,
        "dob": record.dob,
        "last_mailed_date": record.last_mailed_date,
        "key_code": record.key_code,
    }


def execute_pipeline(run_id: str) -> dict:
    db = SessionLocal()
    try:
        run = db.query(Run).filter(Run.id == run_id).first()
        if run is None:
            return {"run_id": run_id, "status": "MISSING"}
        if run.status in {"COMPLETED", "NEEDS_REVIEW", "REJECTED_BY_USER", "REJECTED_INTAKE"}:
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

        def execute_intake():
            started = time.monotonic()
            total = len(_load_raw_input(run, layout, policy_for(db, layout)))
            if population:
                total += population.record_count
            if seed_file:
                total += seed_file.record_count
            _checkpoint(
                db,
                run,
                "INTAKE",
                counts={
                    "in_count": total,
                    "passed_count": total,
                    "changed_count": 0,
                    "rejected_count": 0,
                },
                started=started,
            )
            db.commit()

        def execute_file_standardisation():
            started = time.monotonic()
            rows = _load_raw_input(run, layout, policy_for(db, layout))
            validation_rules = dict(widget_rules("FILE_STANDARDISATION").validation_rules_json or {})
            standard_fields = (
                "first_name", "last_name", "address_1", "address_2", "city", "state", "zip", "dob", "last_mailed_date",
            )
            extras = sorted({key for row in rows for key in row if key not in standard_fields})
            required_fields = set(validation_rules.get("required_fields") or [])
            fields = [field for field in standard_fields if field in layout.column_map_json.values() or field in required_fields] + extras
            buffer = io.StringIO(newline="")
            writer = csv.DictWriter(buffer, fieldnames=[field.upper() for field in fields], extrasaction="ignore", lineterminator="\n")
            writer.writeheader()
            def standard_value(field: str, value: object) -> str:
                if value is None:
                    return ""
                if isinstance(value, (datetime, date)):
                    return value.strftime("%Y-%m-%d")
                text = str(value).strip()
                if field == "zip":
                    if re.fullmatch(r"\d+\.0+", text):
                        text = text.partition(".")[0]
                    if text.isdigit() and len(text) <= 5:
                        text = text.zfill(5)
                    elif text.isdigit() and len(text) == 9:
                        text = f"{text[:5]}-{text[5:]}"
                return text
            writer.writerows({key.upper(): standard_value(key, value) for key, value in row.items()} for row in rows)
            artifact = storage_client.put_bytes(f"runs/{run.id}/standardized/fmg_standard.csv", buffer.getvalue().encode("utf-8"))
            renamed = any(source.casefold() != target.casefold() for source, target in layout.column_map_json.items())
            _checkpoint(db, run, "FILE_STANDARDISATION", counts={
                "in_count": len(rows), "passed_count": len(rows), "changed_count": len(rows) if renamed else 0, "rejected_count": 0,
            }, started=started, artifact_uri=artifact)
            db.commit()

        def execute_validation():
            started = time.monotonic()
            rows = _load_input(run, layout, policy_for(db, layout), db)
            prospect_count = len(rows)
            if population:
                rows.extend({**row, "partner_customer_id": row["member_id"]} for row in population.rows)
            seed_start = len(rows)
            if seed_file:
                rows.extend({**row, "partner_customer_id": f"SEED-{seed_file.id}-{i}"} for i, row in enumerate(seed_file.rows, 1))
            rules = dict(widget_rules("VALIDATION").validation_rules_json or {})
            threshold_ruleset_id = widgets.get("VALIDATION", {}).get("threshold_ruleset_id")
            if threshold_ruleset_id:
                threshold_ruleset = db.get(RulesetVersion, threshold_ruleset_id)
                threshold_validation = (threshold_ruleset.validation_rules_json or {}) if threshold_ruleset else {}
                for age_field in ("min_age", "max_age"):
                    if age_field in threshold_validation:
                        rules[age_field] = threshold_validation[age_field]
            results = validate_records(rows, rules)
            for index, rule, matches in triggered_rules(rows, rules.get("phase_rules", []), "before"):
                reason = f"BEFORE_RULE_{index}"
                if rule.action == "alert":
                    notify_run_event(db, run, "PHASE_RULE_ALERT", step_name=reason)
                else:
                    for i in matches:
                        results[i] = ValidationResult("REJECTED", (*results[i].reason_codes, reason))
            for index, (row, result) in enumerate(zip(rows, results)):
                record = persist_validation_result(
                    db,
                    run_id=run.id,
                    partner_id=run.partner_id,
                    raw_row_num=index + 1,
                    record=row,
                    result=result,
                )
                if index >= seed_start:
                    _lineage(db, record, "SEED_INPUT", {}, {"file_id": seed_file.id, "source_row": index - seed_start + 2})
                elif index >= prospect_count:
                    _lineage(db, record, "MEMBER_INPUT", {}, {
                        "population_id": population.id, "source_row": index - prospect_count + 2,
                        "s3_key": universe_config.get("member_s3_key"),
                        "member_id": row["member_id"], "product": row["product_code"],
                    })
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

        def execute_hygiene():
            started = time.monotonic()
            records = _passed_records(db, run.id)
            results = standardize_records(
                [_record_dict(record) for record in records], {}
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

        def execute_cass():
            started = time.monotonic()
            records = _passed_records(db, run.id)
            pinned_references = run.reference_version_ids or {}
            version_id = int(pinned_references.get("CASS", 0))
            reference_version = db.query(ReferenceVersion).filter(ReferenceVersion.id == version_id).first() if version_id else None
            reference_key = pinned_references.get("CASS_S3_KEY") or (reference_version.storage_uri if reference_version else None)
            reference_bytes = storage_client.get_bytes(reference_key) if reference_key else None
            reference = (
                pl.read_parquet(io.BytesIO(reference_bytes))
                if reference_bytes and reference_key.lower().endswith(".parquet")
                else pl.read_csv(io.BytesIO(reference_bytes), infer_schema=False)
                if reference_bytes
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
                if result.dpv_status in {"UNVERIFIED", "NOT_DELIVERABLE"}:
                    record.status = "UNVERIFIED" if result.dpv_status == "UNVERIFIED" else "FAILED_CASS"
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

        def execute_ncoa():
            started = time.monotonic()
            records = _passed_records(db, run.id)
            pinned_references = run.reference_version_ids or {}
            version_id = int(pinned_references.get("NCOA", 0))
            reference_version = db.query(ReferenceVersion).filter(ReferenceVersion.id == version_id).first() if version_id else None
            reference_key = pinned_references.get("NCOA_S3_KEY") or (reference_version.storage_uri if reference_version else None)
            reference_bytes = storage_client.get_bytes(reference_key) if reference_key else None
            reference = (
                pl.read_parquet(io.BytesIO(reference_bytes))
                if reference_bytes and reference_key.lower().endswith(".parquet")
                else pl.read_csv(io.BytesIO(reference_bytes), infer_schema_length=100)
                if reference_bytes
                else pl.DataFrame()
            )
            months = flags.get("ncoa_months")
            if months and "move_date" in reference.columns:
                as_of = date.fromisoformat(run.received_date[:10])
                year, month_index = divmod(as_of.year * 12 + as_of.month - 1 - months, 12)
                month = month_index + 1
                cutoff = date(year, month, min(as_of.day, calendar.monthrange(year, month)[1]))
                moved = pl.col("move_date").cast(pl.String).str.to_date("%Y-%m-%d", strict=False)
                reference = reference.filter(moved.is_between(cutoff, as_of))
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

        def execute_match_key():
            started = time.monotonic()
            records = _passed_records(db, run.id)
            changed = 0
            for record in records:
                result = generate_match_key(
                    _record_dict(record), widget_rules("MATCH_KEY").match_key_config_json or {}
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

        def execute_deduplication():
            started = time.monotonic()
            summary = deduplicate_run(
                db, run_id=run.id, match_key_config=widget_rules("DEDUPLICATION").match_key_config_json or {}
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

        def execute_suppression():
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

        def execute_client_suppression():
            started = time.monotonic()
            summary = suppress_client_records(db, run_id=run.id, partner_id=run.partner_id)
            _checkpoint(db, run, "CLIENT_SUPPRESSION", counts={
                "in_count": summary.in_count,
                "passed_count": summary.passed_count,
                "changed_count": 0,
                "rejected_count": summary.suppressed_count,
            }, started=started)
            db.commit()

        def execute_tolerance():
            started = time.monotonic()
            survivors = db.query(ProspectRecord.id).filter_by(run_id=run.id, status="PASSED").count()
            # Recording a checkpoint evaluates the pinned tolerances for all steps.
            _checkpoint(db, run, "TOLERANCE", counts={"in_count": survivors, "passed_count": survivors}, started=started)
            db.commit()

        def execute_selection():
            started = time.monotonic()
            counts = _run_selection(db, run, campaign, widget_rules("SELECTION"), seed_config=seed_config)
            _checkpoint(db, run, "SELECTION", counts=counts, started=started)
            db.commit()

        def execute_fulfilment_qc():
            started = time.monotonic()
            settings = widgets.get("FULFILMENT_QC", {})
            required_fields = settings.get("required_fields", [
                "first_name", "last_name", "address_1", "city", "state", "zip", "key_code", "spoken_key",
            ])
            records = db.query(ProspectRecord).filter_by(run_id=run.id).order_by(ProspectRecord.raw_row_num).all()
            mail_records = [record for record in records if record.status == "MAILED"]
            issues = []
            if len(mail_records) > campaign.max_mail_quantity:
                issues.append(f"Mail record count {len(mail_records)} exceeds campaign limit {campaign.max_mail_quantity}.")

            key_lines = db.query(RecordLineage).filter_by(run_id=run.id, step_name="SPOKEN_KEY").all()
            spoken_keys = {line.record_id: (line.after_snapshot_json or {}).get("spoken_key") for line in key_lines}
            media_lines = db.query(RecordLineage).filter_by(run_id=run.id, step_name="MEDIA_LINK").all() if "MEDIA_LINK" in steps else []
            media = {line.record_id: line.after_snapshot_json or {} for line in media_lines}
            media_fields = tuple(dict.fromkeys(field for values in media.values() for field in values))
            output_fields = list(MAIL_OUTPUT_FIELDS)
            if "SPOKEN_KEY" in steps:
                output_fields.append("spoken_key")
            output_fields.extend(media_fields)
            output_field_set = set(output_fields)
            if len(output_fields) != len(output_field_set):
                issues.append("The output file has duplicate column names.")
            absent_required = sorted(set(required_fields) - output_field_set)
            if absent_required:
                issues.append("Mandatory fields are missing from the output structure: " + ", ".join(absent_required) + ".")

            blank_counts = {field: 0 for field in required_fields}
            malformed_rows = 0
            for record in mail_records:
                row = _mailing_fields(record)
                if "SPOKEN_KEY" in steps:
                    row["spoken_key"] = spoken_keys.get(record.id)
                row.update(media.get(record.id, {}))
                if set(row) != output_field_set:
                    malformed_rows += 1
                for field in required_fields:
                    value = row.get(field)
                    if value is None or not str(value).strip():
                        blank_counts[field] += 1
            for field, count in blank_counts.items():
                if count:
                    issues.append(f"{count} mail record(s) have a blank mandatory field: {field}.")
            if malformed_rows:
                issues.append(f"{malformed_rows} mail record(s) do not match the expected output structure.")

            counts = {
                "in_count": len(mail_records),
                "passed_count": len(mail_records) if not issues else 0,
                "changed_count": 0,
                "rejected_count": len(issues),
            }
            if issues:
                run.status = "NEEDS_REVIEW"
                run.failure_reason = "Fulfilment QC failed: " + " ".join(issues)
            report = {"run_id": run.id, "step_name": "FULFILMENT_QC", "counts": counts,
                      "issues": issues, "completed_at": datetime.now(timezone.utc).isoformat()}
            artifact_uri = storage_client.put_bytes(
                f"runs/{run.id}/checkpoints/fulfilment_qc.json", json.dumps(report).encode()
            )
            _checkpoint(db, run, "FULFILMENT_QC", counts=counts, started=started, artifact_uri=artifact_uri)
            db.commit()

        def execute_output():
            started = time.monotonic()
            counts = _write_outputs(db, run, spoken_keys="SPOKEN_KEY" in steps, media_link="MEDIA_LINK" in steps, seed_config=seed_config)
            _checkpoint(db, run, "OUTPUT", counts=counts, started=started)
            db.commit()

        instructions = db.get(RunInstructions, run.id)
        flags = db.get(ClientInstructions, instructions.instructions_id).flags if instructions else {}
        binding = db.get(RunPipeline, run.id)
        version = db.get(PipelineVersion, binding.version_id) if binding else None
        skip = set(skipped_steps(db, version)) if version else set()
        if version and ("VALIDATION" not in version.steps or "VALIDATION" in skip):
            raise ValueError("Validation is required to create pipeline records. Enable the Validation widget and publish a new pipeline version.")
        steps = ordered_steps(step for step in version.steps if step not in skip) if version else DEFAULT_STEPS

        widgets = stage_settings(db, version)

        seed_config = None if "SEED_BUILD" in skip else widgets.get("SEED_BUILD")
        if not seed_config or not seed_config.get("seed_id"):
            seed_config = None
        seed_file = db.get(SeedAddressFile, seed_config["seed_id"]) if seed_config else None
        population = None
        universe_config = widgets.get("UNIVERSE", {})
        if "UNIVERSE" in steps and universe_config.get("population_id"):
            population = db.query(MemberPopulation).filter_by(id=universe_config["population_id"],
                                                              partner_id=run.partner_id, status="PUBLISHED").one()
        elif "UNIVERSE" in steps and universe_config.get("member_s3_key"):
            member_rows = _read_member_holdings_s3(universe_config["member_s3_key"])
            population = SimpleNamespace(id=None, filename=universe_config["member_s3_key"],
                                         rows=member_rows, record_count=len(member_rows))

        def execute_universe():
            started = time.monotonic()
            inputs = {line.record_id: line.after_snapshot_json for line in db.query(RecordLineage).filter_by(
                run_id=run.id, step_name="MEMBER_INPUT")}
            records = _passed_records(db, run.id)
            max_member_records = widgets.get("UNIVERSE", {}).get("max_member_records", 1000)
            match_config = widget_rules("MEMBER_MATCH").match_key_config_json or {}
            survivors = {}
            memberships = {}
            merged = 0
            over_member_limit = 0
            added_member_records = 0
            for record in records:
                key = generate_match_key(_record_dict(record), match_config).match_key
                origin = inputs.get(record.id)
                if origin:
                    memberships.setdefault(key, []).append(origin)
                    if key in survivors:
                        record.status = "DUPLICATE"
                        record.final_step = "UNIVERSE"
                        record.reason_code = "POPULATION_OVERLAP"
                        record.reason_codes_json = [record.reason_code]
                        record.survivor_record_id = survivors[key].id
                        _lineage(db, record, "UNIVERSE", {}, {"survivor": survivors[key].id},
                                 status=record.status, reason=record.reason_code)
                        merged += 1
                        continue
                survivors.setdefault(key, record)
            for record in records:
                if record.status != "PASSED":
                    continue
                matches = memberships.get(generate_match_key(_record_dict(record), match_config).match_key, [])
                products = sorted({str(member.get("product", "")).strip().upper() for member in matches if member.get("product")})
                audience_type = "EXISTING_CUSTOMER" if products else "PROSPECT"
                is_member_only_record = inputs.get(record.id) is not None
                reason = None
                if is_member_only_record and products:
                    if added_member_records >= max_member_records:
                        reason = "UNIVERSE_MEMBER_LIMIT"
                        record.status = "OVER_CAP"
                        record.final_step = "UNIVERSE"
                        over_member_limit += 1
                    else:
                        added_member_records += 1
                if reason:
                    record.reason_code = reason
                    record.reason_codes_json = [*(record.reason_codes_json or []), reason]
                _lineage(db, record, "UNIVERSE", {}, {
                    "members": matches,
                    "known_products": products,
                    "audience_type": audience_type,
                    "member_added_from_population": bool(is_member_only_record and not reason),
                }, status=record.status, reason=reason)
            _checkpoint(db, run, "UNIVERSE", counts={"in_count": len(records),
                        "passed_count": len(records) - merged - over_member_limit,
                        "changed_count": added_member_records,
                        "rejected_count": merged + over_member_limit}, started=started)
            db.commit()

        def widget_rules(step):
            widget = widgets.get(step, {})
            selected_ruleset_id = widget.get("ruleset_id")
            if step == "VALIDATION":
                selected_ruleset_id = widget.get("threshold_ruleset_id") or selected_ruleset_id
            if step == "DEDUPLICATION":
                selected_ruleset_id = (widgets.get("DEDUPLICATION", {}).get("ruleset_id")
                                       or widgets.get("MEMBER_MATCH", {}).get("ruleset_id")
                                       or widgets.get("MATCH_KEY", {}).get("ruleset_id")
                                       or selected_ruleset_id)
            elif step in {"MATCH_KEY", "MEMBER_MATCH"}:
                selected_ruleset_id = (widgets.get("MEMBER_MATCH", {}).get("ruleset_id")
                                       or widgets.get("MATCH_KEY", {}).get("ruleset_id")
                                       or selected_ruleset_id)
            if selected_ruleset_id:
                return db.get(RulesetVersion, selected_ruleset_id)
            section_by_step = {
                "FILE_STANDARDISATION": "VALIDATION",
                "VALIDATION": "VALIDATION",
                "POST_AUDIT": "VALIDATION",
                "HYGIENE": "HYGIENE",
                "CASS": "HYGIENE",
                "NCOA": "HYGIENE",
                "MATCH_KEY": "MATCHING",
                "DEDUPLICATION": "MATCHING",
                "MEMBER_MATCH": "MATCHING",
                "SELECTION": "SCORING",
            }
            section = section_by_step.get(step)
            if section:
                section_ruleset = published_ruleset_section_for(db, section, run.partner_id)
                if section_ruleset:
                    return section_ruleset
            return ruleset

        def execute_state_filter():
            started = time.monotonic()
            state_settings = widgets.get("STATE_FILTER", {})
            media_settings = widgets.get("MEDIA_LINK", {})
            media_is_active = "MEDIA_LINK" in steps
            configured_campaign_id = media_settings.get("campaign_id") if media_is_active else state_settings.get("campaign_id")
            if configured_campaign_id is None and not media_is_active:
                legacy_campaign_ids = media_settings.get("campaign_ids") or []
                configured_campaign_id = legacy_campaign_ids[0] if len(legacy_campaign_ids) == 1 else None
            if configured_campaign_id is not None and configured_campaign_id != campaign.id:
                raise ValueError("The run campaign does not match the campaign selected for State filter.")
            states = {
                str(value).strip().upper()
                for value in (run.campaign_target_states_json or campaign.target_states_json or [])
                if str(value).strip()
            }
            records = _passed_records(db, run.id)
            rejected = 0
            for record in records:
                state = (record.state or "").strip().upper()
                if states and state not in states:
                    record.status = "SUPPRESSED"
                    record.reason_code = "STATE_FILTER_EXCLUDED"
                    record.reason_codes_json = [record.reason_code]
                    record.final_step = "STATE_FILTER"
                    rejected += 1
                _lineage(db, record, "STATE_FILTER", {}, {
                    "pipeline_version_id": version.id,
                    "state": state,
                    "campaign_target_states": sorted(states),
                },
                         status=record.status, reason=record.reason_code)
            _checkpoint(db, run, "STATE_FILTER", counts={"in_count": len(records), "passed_count": len(records)-rejected,
                        "changed_count": 0, "rejected_count": rejected}, started=started)
            db.commit()

        def execute_member_match():
            started = time.monotonic()
            sources = binding.member_sources
            if not sources and not population:
                raise ValueError("Member Match requires a published policyholder list.")
            assembled = {line.record_id: line.after_snapshot_json.get("members", []) for line in
                         db.query(RecordLineage).filter_by(run_id=run.id, step_name="UNIVERSE")} if population else {}
            match_config = widget_rules("MEMBER_MATCH").match_key_config_json or {}
            holdings = {}
            matched_policyholders = set()
            members = db.query(Policyholder).filter(
                Policyholder.reference_version_id.in_([int(key) for key in sources]),
                (Policyholder.partner_id == run.partner_id) | Policyholder.partner_id.is_(None),
            )
            for member in members:
                member_values = {
                    "first_name": member.first_name,
                    "last_name": member.last_name,
                    "address_1": member.address_std,
                    "address_std": member.address_std,
                    "zip": member.zip5,
                    "zip5": member.zip5,
                }
                key = generate_match_key(member_values, match_config).match_key
                matched_policyholders.add(key)
                product = (sources.get(str(member.reference_version_id)) or "").strip().upper()
                if product:
                    holdings.setdefault(key, set()).add(product)
            records = _passed_records(db, run.id)
            rejected = 0
            for record in records:
                before_key = record.match_key
                match_key = record.match_key or generate_match_key(_record_dict(record), match_config).match_key
                record.match_key = match_key
                products = holdings.get(match_key, set())
                matched = assembled.get(record.id, [])
                products = products.union(m["product"] for m in matched)
                is_member = bool(products or matched or match_key in matched_policyholders)
                reason = None
                target_product = (run.product_code or "").strip().upper()
                if target_product and target_product in {str(product).strip().upper() for product in products}:
                    reason = "ALREADY_OWNS_CAMPAIGN_PRODUCT"
                if reason:
                    rejected += 1
                    record.status = "SUPPRESSED"
                    record.final_step = "MEMBER_MATCH"
                    record.reason_code = reason
                    record.reason_codes_json = [reason]
                _lineage(db, record, "MEMBER_MATCH", {"match_key": before_key}, {
                    "stream": "MEMBER" if is_member else "PROSPECT",
                    "match_key": match_key,
                    "member_ids": sorted({m["member_id"] for m in matched}),
                    "known_products": sorted(product for product in products if product),
                }, status=record.status, reason=reason)
            _checkpoint(db, run, "MEMBER_MATCH", counts={
                "in_count": len(records), "passed_count": len(records) - rejected,
                "changed_count": 0, "rejected_count": rejected,
            }, started=started)
            db.commit()

        def execute_prospect_split():
            started = time.monotonic()
            membership = {
                line.record_id: line.after_snapshot_json
                for line in db.query(RecordLineage).filter_by(run_id=run.id, step_name="MEMBER_MATCH")
            }
            records = _passed_records(db, run.id)
            rejected = 0
            for record in records:
                member_match = membership.get(record.id, {})
                reason = None
                if member_match.get("stream") == "MEMBER":
                    reason = "EXISTING_MEMBER_EXCLUDED"
                    record.status = "SUPPRESSED"
                    record.final_step = "PROSPECT_SPLIT"
                    record.reason_code = reason
                    record.reason_codes_json = [*(record.reason_codes_json or []), reason]
                    rejected += 1
                _lineage(db, record, "PROSPECT_SPLIT", {}, {
                    "stream": "EXCLUDED_MEMBER" if reason else member_match.get("stream", "PROSPECT"),
                    "member_only_output": False,
                }, status=record.status, reason=reason)
            _checkpoint(db, run, "PROSPECT_SPLIT", counts={
                "in_count": len(records), "passed_count": len(records) - rejected,
                "changed_count": 0, "rejected_count": rejected,
            }, started=started)
            db.commit()

        def execute_post_audit():
            started = time.monotonic()
            records = _passed_records(db, run.id)
            rows = [_record_dict(record) for record in records]
            rules = widget_rules("POST_AUDIT").validation_rules_json or {}
            rejected = set()
            for index, rule, matches in triggered_rules(rows, rules.get("phase_rules", []), "after"):
                reason = f"AFTER_RULE_{index}"
                if rule.action == "alert":
                    notify_run_event(db, run, "PHASE_RULE_ALERT", step_name=reason)
                for i in matches:
                    record = records[i]
                    if rule.action == "drop":
                        rejected.add(i)
                        record.status = "REJECTED"
                        record.final_step = "POST_AUDIT"
                        record.reason_codes_json = [*(record.reason_codes_json or []), reason]
                        record.reason_code = record.reason_codes_json[0]
                    _lineage(db, record, "POST_AUDIT", {}, {"rule": index, "action": rule.action},
                             status=record.status, reason=reason)
            _checkpoint(db, run, "POST_AUDIT", counts={"in_count": len(records),
                        "passed_count": len(records) - len(rejected), "rejected_count": len(rejected)}, started=started)
            db.commit()

        def execute_media_link():
            started = time.monotonic()
            media_settings = widgets.get("MEDIA_LINK", {})
            selected_media_campaign_id = media_settings.get("campaign_id")
            legacy_campaign_ids = media_settings.get("campaign_ids")
            if selected_media_campaign_id is None and legacy_campaign_ids is not None:
                if len(legacy_campaign_ids) != 1:
                    raise ValueError("The pipeline Media link stage must select exactly one campaign.")
                selected_media_campaign_id = legacy_campaign_ids[0]
            # A partner without a published pipeline uses the standard default
            # workflow. Its run-level campaign is the only available selection.
            if selected_media_campaign_id is None and version is None:
                selected_media_campaign_id = campaign.id
            if selected_media_campaign_id != campaign.id:
                raise ValueError("The run campaign does not match the campaign selected in the Media link stage.")
            if not campaign.campaign_code or not campaign.offer_code:
                raise ValueError("The selected campaign is missing its generated campaign and offer codes.")
            values = {"campaign_code": campaign.campaign_code, "offer_code": campaign.offer_code}
            records = db.query(ProspectRecord).filter_by(run_id=run.id).order_by(ProspectRecord.raw_row_num).all()
            for record in records:
                _lineage(db, record, "MEDIA_LINK", {}, values, status=record.status, reason=record.reason_code)
            passed = sum(record.status == "PASSED" for record in records)
            _checkpoint(db, run, "MEDIA_LINK", counts={"in_count": len(records), "passed_count": passed,
                        "changed_count": len(records), "rejected_count": len(records) - passed}, started=started)
            db.commit()

        def execute_seed_build():
            started = time.monotonic()
            if not seed_config:
                _checkpoint(db, run, "SEED_BUILD", counts={"in_count": 0, "passed_count": 0}, started=started)
                db.commit()
                return
            seeds = db.query(ProspectRecord).join(RecordLineage, RecordLineage.record_id == ProspectRecord.id).filter(
                ProspectRecord.run_id == run.id, ProspectRecord.status == "PASSED",
                RecordLineage.step_name == "SEED_INPUT").order_by(ProspectRecord.raw_row_num).all()
            quantity = seed_config["quantity"]
            if seed_config["cap_mode"] == "inside":
                quantity = min(quantity, campaign.max_mail_quantity)
            for index, record in enumerate(seeds):
                if index >= quantity:
                    record.status = "OVER_CAP"
                    record.final_step = "SEED_BUILD"
                    record.reason_code = "TEST_COPY_LIMIT"
                    record.reason_codes_json = [record.reason_code]
                _lineage(db, record, "SEED_BUILD", {}, {"test_copy": True},
                         status=record.status, reason=record.reason_code)
            passed = min(len(seeds), quantity)
            _checkpoint(db, run, "SEED_BUILD", counts={"in_count": len(seeds), "passed_count": passed,
                        "rejected_count": len(seeds) - passed}, started=started)
            db.commit()

        def execute_spoken_key():
            started = time.monotonic()
            settings = widgets.get("SPOKEN_KEY", {})
            records = db.query(ProspectRecord).filter_by(run_id=run.id).all()
            for record in records:
                identifier = record.id.replace("-", "").upper()
                key = settings.get("prefix", "") + identifier + settings.get("suffix", "")
                _lineage(db, record, "SPOKEN_KEY", {}, {"spoken_key": key}, status=record.status,
                         reason=record.reason_code)
            _checkpoint(db, run, "SPOKEN_KEY", counts={"in_count": len(records), "passed_count": len(records),
                        "changed_count": len(records)}, started=started)
            db.commit()

        def execute_custom_widget(step: str):
            started = time.monotonic()
            releases = bound_widgets(db, version.id) if version else {}
            release = releases.get(step)
            definition = db.get(CustomWidgetDefinition, release.id) if release else None
            if not release or not definition:
                raise ValueError(f"Published custom widget code for {step} is unavailable.")
            records = _passed_records(db, run.id)
            candidates = []
            before_rows = {}
            for record in records:
                before = _record_dict(record)
                before.update(record_id=record.id, key_code=record.key_code, status=record.status)
                before_rows[record.id] = before
                candidates.append(before)
            try:
                output = run_custom_widget(definition.execution_mode, definition.source_code,
                                           candidates, widgets.get(step, release.settings or {}))
            except CustomWidgetValidationError as exc:
                raise ValueError(f"Custom widget {definition.widget_key} failed: {exc}") from exc
            changed = rejected = 0
            for record in records:
                before = before_rows[record.id]
                updates = output.get(record.id)
                if updates is None:
                    updates = {"status": "REJECTED", "reason_code": "CUSTOM_WIDGET_FILTERED"}
                record_updates = {key: value for key, value in updates.items() if key in {
                    "first_name", "last_name", "address_1", "address_2", "city", "state", "zip", "zip_code", "dob", "last_mailed_date", "key_code"
                }}
                for field, value in record_updates.items():
                    normalized_field = "zip_code" if field == "zip" else field
                    current_value = getattr(record, normalized_field)
                    if current_value != value:
                        changed += 1
                    setattr(record, normalized_field, None if value is None else str(value))
                if updates.get("status") == "REJECTED":
                    rejected += 1
                    record.status = "REJECTED"
                    record.final_step = step
                    record.reason_code = updates.get("reason_code") or "CUSTOM_WIDGET_RULE"
                    record.reason_codes_json = list(dict.fromkeys([*(record.reason_codes_json or []), record.reason_code]))
                after = _record_dict(record)
                after.update(key_code=record.key_code, status=record.status)
                _lineage(db, record, step, before, after, status=record.status,
                         reason=record.reason_code if record.status == "REJECTED" else None)
            _checkpoint(db, run, step, counts={"in_count": len(records), "passed_count": len(records) - rejected,
                        "changed_count": changed, "rejected_count": rejected}, started=started)
            db.commit()

        handlers = {
            "SEED_BUILD": execute_seed_build,
            "FILE_STANDARDISATION": execute_file_standardisation,
            "POST_AUDIT": execute_post_audit,
            "MEDIA_LINK": execute_media_link,
            "SPOKEN_KEY": execute_spoken_key,
            "INTAKE": execute_intake,
            "VALIDATION": execute_validation,
            "HYGIENE": execute_hygiene,
            "CASS": execute_cass,
            "NCOA": execute_ncoa,
            "MATCH_KEY": execute_match_key,
            "DEDUPLICATION": execute_deduplication,
            "SUPPRESSION": execute_suppression,
            "CLIENT_SUPPRESSION": execute_client_suppression,
            "TOLERANCE": execute_tolerance,
            "SELECTION": execute_selection,
            "FULFILMENT_QC": execute_fulfilment_qc,
            "OUTPUT": execute_output,
            "UNIVERSE": execute_universe,
            "MEMBER_MATCH": execute_member_match,
            "PROSPECT_SPLIT": execute_prospect_split,
            "STATE_FILTER": execute_state_filter,
        }
        for custom_step in (step for step in steps if step.startswith("CW_")):
            handlers[custom_step] = lambda step=custom_step: execute_custom_widget(step)
        for step in steps:
            if not _is_checkpointed(db, run.id, step):
                handlers[step]()
            if run.status == "NEEDS_REVIEW":
                break
        else:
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
