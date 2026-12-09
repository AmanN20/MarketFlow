"""Deterministic suppression lookups and pipeline persistence."""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping

from sqlalchemy.orm import Session

from app.db.models import DeceasedRecord, DoNotMailRecord, InactiveBankCustomer, Policyholder, PriorResponder, ProspectRecord, RecordLineage, Run, RunStepMetric


@dataclass(frozen=True)
class SuppressionSummary:
    in_count: int
    passed_count: int
    suppressed_count: int
    reason_breakdown: dict[str, int]


def build_match_key(record: Mapping[str, object]) -> str:
    def normalise(value: object) -> str:
        return " ".join(str(value or "").upper().strip().split())

    address = record.get("address_std") or record.get("address_1")
    zip5 = record.get("zip5") or str(record.get("zip") or record.get("zip_code") or "").split("-", 1)[0]
    return "|".join(normalise(value) for value in (record.get("first_name"), record.get("last_name"), address, zip5))


def find_suppression_reasons(db: Session, record: Mapping[str, object], *, partner_id: int | None = None) -> list[str]:
    """Return every matching exclusion reason without deleting the input record."""
    match_key = build_match_key(record)
    reasons: list[str] = []
    if db.query(DeceasedRecord.id).filter(DeceasedRecord.match_key == match_key, DeceasedRecord.is_active.is_(True)).first():
        reasons.append("SUPP_DECEASED")
    if db.query(DoNotMailRecord.id).filter(DoNotMailRecord.match_key == match_key, DoNotMailRecord.is_active.is_(True)).first():
        reasons.append("SUPP_DO_NOT_MAIL")
    policyholder_query = db.query(Policyholder.id).filter(Policyholder.match_key == match_key, Policyholder.is_active.is_(True))
    if partner_id is not None:
        policyholder_query = policyholder_query.filter((Policyholder.partner_id == partner_id) | (Policyholder.partner_id.is_(None)))
    if policyholder_query.first():
        reasons.append("SUPP_EXISTING_POLICYHOLDER")
    inactive_query = db.query(InactiveBankCustomer.id).filter(InactiveBankCustomer.match_key == match_key, InactiveBankCustomer.is_active.is_(True))
    if partner_id is not None:
        inactive_query = inactive_query.filter((InactiveBankCustomer.partner_id == partner_id) | (InactiveBankCustomer.partner_id.is_(None)))
    if inactive_query.first():
        reasons.append("SUPP_INACTIVE_BANK_CUSTOMER")
    if db.query(PriorResponder.id).filter(PriorResponder.match_key == match_key, PriorResponder.is_active.is_(True)).first():
        reasons.append("SUPP_PRIOR_RESPONDER")
    return reasons


def _record_values(record: ProspectRecord) -> dict[str, object]:
    return {
        "first_name": record.first_name,
        "last_name": record.last_name,
        "address_1": record.address_1,
        "zip_code": record.zip_code,
    }


def suppress_run(db: Session, *, run_id: str, partner_id: int) -> SuppressionSummary:
    """Apply active named suppression datasets to deduplicated run records.

    Original records remain stored. Matching records are marked SUPPRESSED and
    retain every matching reason in both the record and its lineage. Repeating
    the station returns its existing metric without adding duplicate history.
    """
    existing_metric = db.query(RunStepMetric).filter(
        RunStepMetric.run_id == run_id,
        RunStepMetric.step_name == "SUPPRESSION",
    ).first()
    if existing_metric:
        return SuppressionSummary(
            in_count=existing_metric.in_count,
            passed_count=existing_metric.passed_count,
            suppressed_count=existing_metric.rejected_count,
            reason_breakdown=existing_metric.reason_breakdown_json or {},
        )

    run = db.query(Run).filter(Run.id == run_id, Run.partner_id == partner_id).first()
    if run is None:
        raise ValueError("Run was not found")
    records = db.query(ProspectRecord).filter(
        ProspectRecord.run_id == run_id,
        ProspectRecord.status == "PASSED",
    ).order_by(ProspectRecord.raw_row_num).all()
    reason_breakdown: dict[str, int] = {}
    suppressed_count = 0
    for record in records:
        reasons = find_suppression_reasons(db, _record_values(record), partner_id=partner_id)
        record.final_step = "SUPPRESSION"
        if reasons:
            suppressed_count += 1
            record.status = "SUPPRESSED"
            record.reason_code = reasons[0]
            record.reason_codes_json = list(dict.fromkeys([*(record.reason_codes_json or []), *reasons]))
            for reason in reasons:
                reason_breakdown[reason] = reason_breakdown.get(reason, 0) + 1
            lineage_status = "SUPPRESSED"
        else:
            lineage_status = "PASSED"
        db.add(RecordLineage(
            record_id=record.id,
            run_id=run_id,
            step_name="SUPPRESSION",
            status=lineage_status,
            reason_code=reasons[0] if reasons else None,
            reason_codes_json=reasons,
            before_snapshot_json={"status": "PASSED"},
            after_snapshot_json={"status": lineage_status, "suppression_reasons": reasons},
        ))

    summary = SuppressionSummary(
        in_count=len(records),
        passed_count=len(records) - suppressed_count,
        suppressed_count=suppressed_count,
        reason_breakdown=reason_breakdown,
    )
    db.add(RunStepMetric(
        run_id=run_id,
        step_name="SUPPRESSION",
        in_count=summary.in_count,
        passed_count=summary.passed_count,
        changed_count=0,
        rejected_count=summary.suppressed_count,
        tolerance_status="OK",
        reason_breakdown_json=summary.reason_breakdown,
    ))
    run.current_step = "SUPPRESSION"
    if run.status == "QUEUED":
        run.status = "RUNNING"
    return summary
