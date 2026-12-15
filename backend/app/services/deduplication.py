"""Deterministic intra-file and same-campaign deduplication."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Mapping, Sequence

from sqlalchemy.orm import Session

from app.db.models import ProspectRecord, RecordLineage, Run, RunStepMetric
from app.services.match_key import generate_match_key
from app.services.tolerance import evaluate_run_tolerances


DEDUPLICATION_STEP = "DEDUPLICATION"
DUPLICATE_REASON = "DEDUP_DUPLICATE"
PASSING_STATUSES = frozenset({"PASSED", "MATCH_KEY"})
DUPLICATE_STATUS = DUPLICATE_REASON


@dataclass(frozen=True)
class DeduplicationCandidate:
    """The fields needed to choose a survivor without exposing unnecessary PII."""

    record_id: str
    run_id: str
    campaign_id: int
    match_key: str
    received_date: str
    completeness: int
    raw_row_num: int


@dataclass(frozen=True)
class DeduplicationDecision:
    survivor_id: str
    duplicate_ids: tuple[str, ...]
    match_key: str


@dataclass(frozen=True)
class DeduplicationSummary:
    in_count: int
    survivor_count: int
    duplicate_count: int
    decisions: tuple[DeduplicationDecision, ...]


def _date_value(value: str) -> date:
    try:
        return date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return date.min


def _survivor_sort_key(candidate: DeduplicationCandidate) -> tuple[date, int, int, str]:
    """Most recent record, then most complete, then stable source ordering."""
    return (
        _date_value(candidate.received_date),
        candidate.completeness,
        -candidate.raw_row_num,
        candidate.record_id,
    )


def choose_survivor(candidates: Sequence[DeduplicationCandidate], *, rule: str = "most_recent_then_complete") -> DeduplicationDecision:
    """Choose one record using the configured, documented survivorship rule."""
    if not candidates:
        raise ValueError("At least one candidate is required")
    if rule != "most_recent_then_complete":
        raise ValueError(f"Unsupported deduplication survivorship rule: {rule}")
    ordered = sorted(candidates, key=_survivor_sort_key, reverse=True)
    survivor = ordered[0]
    return DeduplicationDecision(
        survivor_id=survivor.record_id,
        duplicate_ids=tuple(candidate.record_id for candidate in ordered[1:]),
        match_key=survivor.match_key,
    )


def deduplicate_candidates(candidates: Sequence[DeduplicationCandidate], *, rule: str = "most_recent_then_complete") -> DeduplicationSummary:
    """Group candidates by key and return immutable deduplication decisions."""
    groups: dict[str, list[DeduplicationCandidate]] = {}
    for candidate in candidates:
        groups.setdefault(candidate.match_key, []).append(candidate)
    decisions = tuple(choose_survivor(group, rule=rule) for group in groups.values())
    duplicate_count = sum(len(decision.duplicate_ids) for decision in decisions)
    return DeduplicationSummary(
        in_count=len(candidates),
        survivor_count=len(candidates) - duplicate_count,
        duplicate_count=duplicate_count,
        decisions=decisions,
    )


def _record_values(record: ProspectRecord) -> dict[str, object]:
    zip_value = record.zip_code or ""
    return {
        "first_name": record.first_name,
        "last_name": record.last_name,
        "address_1": record.address_1,
        "address_std": record.address_1,
        "zip5": zip_value.split("-", 1)[0],
        "zip": zip_value,
    }


def _completeness(record: ProspectRecord) -> int:
    return sum(bool(value and str(value).strip()) for value in (
        record.first_name,
        record.last_name,
        record.address_1,
        record.city,
        record.state,
        record.zip_code,
        record.dob,
    ))


def _append_lineage(db: Session, record: ProspectRecord, *, status: str, reason_code: str | None = None, survivor_id: str | None = None) -> None:
    db.add(
        RecordLineage(
            record_id=record.id,
            run_id=record.run_id,
            step_name=DEDUPLICATION_STEP,
            status=status,
            reason_code=reason_code,
            reason_codes_json=[reason_code] if reason_code else [],
            match_key=record.match_key,
            before_snapshot_json={"status": record.status, "survivor_record_id": record.survivor_record_id},
            after_snapshot_json={"status": status, "survivor_record_id": survivor_id},
        )
    )


def deduplicate_run(db: Session, *, run_id: str, match_key_config: Mapping[str, object]) -> DeduplicationSummary:
    """Deduplicate a run against all eligible records in its campaign.

    The operation is idempotent for a run: once its metric exists, the stored
    result is returned and no additional lineage or status changes are made.
    Original rows remain in the database; duplicates are marked and linked to
    their survivor for auditability and replay.
    """
    existing_metric = db.query(RunStepMetric).filter(
        RunStepMetric.run_id == run_id,
        RunStepMetric.step_name == DEDUPLICATION_STEP,
    ).first()
    if existing_metric:
        return DeduplicationSummary(
            in_count=existing_metric.in_count,
            survivor_count=existing_metric.passed_count,
            duplicate_count=existing_metric.rejected_count,
            decisions=(),
        )

    run = db.query(Run).filter(Run.id == run_id).first()
    if run is None:
        raise ValueError("Run was not found")

    current_records = (
        db.query(ProspectRecord, Run)
        .join(Run, ProspectRecord.run_id == Run.id)
        .filter(ProspectRecord.run_id == run_id, ProspectRecord.status.in_(PASSING_STATUSES))
        .order_by(ProspectRecord.raw_row_num)
        .all()
    )
    historical_records = (
        db.query(ProspectRecord, Run)
        .join(Run, ProspectRecord.run_id == Run.id)
        .filter(
            Run.campaign_id == run.campaign_id,
            Run.status == "COMPLETED",
            ProspectRecord.run_id != run_id,
            ProspectRecord.match_key.is_not(None),
            ProspectRecord.status == "MAILED",
        )
        .order_by(Run.received_date.desc(), ProspectRecord.raw_row_num)
        .all()
    )
    candidates: list[DeduplicationCandidate] = []
    for record, source_run in current_records:
        result = generate_match_key(_record_values(record), match_key_config)
        if not record.match_key:
            db.add(RecordLineage(
                record_id=record.id,
                run_id=record.run_id,
                step_name="MATCH_KEY",
                status="PASSED",
                match_key=result.match_key,
                before_snapshot_json={"fields": list(result.fields)},
                after_snapshot_json={"match_key": result.match_key},
            ))
        record.match_key = result.match_key
        candidates.append(DeduplicationCandidate(
            record_id=record.id,
            run_id=record.run_id,
            campaign_id=source_run.campaign_id,
            match_key=record.match_key,
            received_date=source_run.received_date,
            completeness=_completeness(record),
            raw_row_num=record.raw_row_num,
        ))

    rule = str(match_key_config.get("survivorship_rule", "most_recent_then_complete"))
    current_summary = deduplicate_candidates(candidates, rule=rule)
    records_by_id = {record.id: record for record, _ in current_records}
    historical_by_key: dict[str, str] = {}
    for record, _ in historical_records:
        historical_key = generate_match_key(_record_values(record), match_key_config).match_key
        historical_by_key.setdefault(historical_key, record.id)

    decisions: list[DeduplicationDecision] = []
    duplicate_count = 0
    for decision in current_summary.decisions:
        current_ids = (decision.survivor_id, *decision.duplicate_ids)
        historical_survivor_id = historical_by_key.get(decision.match_key)
        if historical_survivor_id:
            # A previous run is already the canonical campaign record. Never
            # mutate that historical run; reject every current occurrence.
            decisions.append(DeduplicationDecision(
                survivor_id=historical_survivor_id,
                duplicate_ids=current_ids,
                match_key=decision.match_key,
            ))
            duplicate_count += len(current_ids)
            for current_id in current_ids:
                duplicate = records_by_id[current_id]
                duplicate.status = DUPLICATE_REASON
                duplicate.final_step = DEDUPLICATION_STEP
                duplicate.reason_code = DUPLICATE_REASON
                duplicate.reason_codes_json = list(dict.fromkeys([*(duplicate.reason_codes_json or []), DUPLICATE_REASON]))
                duplicate.survivor_record_id = historical_survivor_id
                _append_lineage(db, duplicate, status=DUPLICATE_REASON, reason_code=DUPLICATE_REASON, survivor_id=historical_survivor_id)
            continue

        decisions.append(decision)
        duplicate_count += len(decision.duplicate_ids)
        survivor = records_by_id[decision.survivor_id]
        survivor.status = "PASSED"
        survivor.final_step = DEDUPLICATION_STEP
        _append_lineage(db, survivor, status="PASSED")
        for duplicate_id in decision.duplicate_ids:
            duplicate = records_by_id[duplicate_id]
            duplicate.status = DUPLICATE_REASON
            duplicate.final_step = DEDUPLICATION_STEP
            duplicate.reason_code = DUPLICATE_REASON
            duplicate.reason_codes_json = list(dict.fromkeys([*(duplicate.reason_codes_json or []), DUPLICATE_REASON]))
            duplicate.survivor_record_id = survivor.id
            _append_lineage(db, duplicate, status=DUPLICATE_REASON, reason_code=DUPLICATE_REASON, survivor_id=survivor.id)

    summary = DeduplicationSummary(
        in_count=len(candidates),
        survivor_count=len(candidates) - duplicate_count,
        duplicate_count=duplicate_count,
        decisions=tuple(decisions),
    )

    db.add(RunStepMetric(
        run_id=run_id,
        step_name=DEDUPLICATION_STEP,
        in_count=summary.in_count,
        passed_count=summary.survivor_count,
        changed_count=0,
        rejected_count=summary.duplicate_count,
        tolerance_status="OK",
        reason_breakdown_json={DUPLICATE_REASON: summary.duplicate_count} if summary.duplicate_count else {},
    ))
    db.flush()
    evaluate_run_tolerances(db, run_id=run_id)
    run.current_step = DEDUPLICATION_STEP
    if run.status == "QUEUED":
        run.status = "RUNNING"
    return summary
