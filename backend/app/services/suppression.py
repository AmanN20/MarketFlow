"""Deterministic suppression lookups and pipeline persistence."""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping
from datetime import date

from sqlalchemy.orm import Session

from app.db.models import Campaign, DeceasedRecord, DoNotMailRecord, InactiveBankCustomer, Policyholder, PriorResponder, ProspectRecord, RecordLineage, Run, RunStepMetric, SuppressionRule
from app.services.tolerance import evaluate_run_tolerances


@dataclass(frozen=True)
class SuppressionSummary:
    in_count: int
    passed_count: int
    suppressed_count: int
    reason_breakdown: dict[str, int]


def _parse_date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def build_match_key(record: Mapping[str, object]) -> str:
    def normalise(value: object) -> str:
        return " ".join(str(value or "").upper().strip().split())

    address = record.get("address_std") or record.get("address_1")
    zip5 = record.get("zip5") or str(record.get("zip") or record.get("zip_code") or "").split("-", 1)[0]
    return "|".join(normalise(value) for value in (record.get("first_name"), record.get("last_name"), address, zip5))


def find_suppression_reasons(
    db: Session,
    record: Mapping[str, object],
    *,
    partner_id: int | None = None,
    reference_version_ids: Mapping[str, object] | None = None,
) -> list[str]:
    """Return every matching exclusion reason without deleting the input record.

    A historical run supplies its pinned reference versions so replay and
    retry use the same suppression data that was selected at intake. When no
    versions are supplied, standalone callers retain the active-list behavior.
    """
    match_key = build_match_key(record)
    reasons: list[str] = []
    pinned = reference_version_ids or {}

    def version_filter(model, ref_type: str):
        version_id = pinned.get(ref_type)
        if version_id is not None:
            return model.reference_version_id == int(version_id)
        return model.is_active.is_(True)

    if db.query(DeceasedRecord.id).filter(DeceasedRecord.match_key == match_key, version_filter(DeceasedRecord, "DECEASED")).first():
        reasons.append("SUPP_DECEASED")
    if db.query(DoNotMailRecord.id).filter(DoNotMailRecord.match_key == match_key, version_filter(DoNotMailRecord, "DO_NOT_MAIL")).first():
        reasons.append("SUPP_DO_NOT_MAIL")
    policyholder_query = db.query(Policyholder.id).filter(Policyholder.match_key == match_key, version_filter(Policyholder, "POLICYHOLDERS"))
    if partner_id is not None:
        policyholder_query = policyholder_query.filter((Policyholder.partner_id == partner_id) | (Policyholder.partner_id.is_(None)))
    if policyholder_query.first():
        reasons.append("SUPP_EXISTING_POLICYHOLDER")
    inactive_query = db.query(InactiveBankCustomer.id).filter(InactiveBankCustomer.match_key == match_key, version_filter(InactiveBankCustomer, "INACTIVE_BANK_CUSTOMERS"))
    if partner_id is not None:
        inactive_query = inactive_query.filter((InactiveBankCustomer.partner_id == partner_id) | (InactiveBankCustomer.partner_id.is_(None)))
    if inactive_query.first():
        reasons.append("SUPP_INACTIVE_BANK_CUSTOMER")
    if db.query(PriorResponder.id).filter(PriorResponder.match_key == match_key, version_filter(PriorResponder, "PRIOR_RESPONDERS")).first():
        reasons.append("SUPP_PRIOR_RESPONDER")
    return reasons


def find_configured_exclusions(
    db: Session,
    record: Mapping[str, object],
    *,
    ruleset_version_id: int,
    product_code: str,
    as_of: str,
) -> list[tuple[str, int]]:
    """Return configured state/product/cooldown reasons with rule IDs."""
    rules = db.query(SuppressionRule).filter(
        SuppressionRule.ruleset_version_id == ruleset_version_id,
        SuppressionRule.product_code == product_code,
    ).all()
    state = str(record.get("state") or "").strip().upper()
    run_date = _parse_date(as_of)
    last_mailed = _parse_date(record.get("last_mailed_date"))
    reasons: list[tuple[str, int]] = []
    for rule in rules:
        excluded_states = {str(value).strip().upper() for value in (rule.excluded_states_json or [])}
        if state and state in excluded_states:
            reasons.append(("SUPP_STATE_EXCLUDED", rule.id))
        if run_date and last_mailed:
            days_since_mail = (run_date - last_mailed).days
            if 0 <= days_since_mail < rule.contact_frequency_days:
                reasons.append(("SUPP_CONTACT_FREQ", rule.id))
    return reasons


def _record_values(record: ProspectRecord) -> dict[str, object]:
    return {
        "first_name": record.first_name,
        "last_name": record.last_name,
        "address_1": record.address_1,
        "zip_code": record.zip_code,
        "state": record.state,
        "last_mailed_date": record.last_mailed_date,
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
    campaign = db.query(Campaign).filter(Campaign.id == run.campaign_id).first()
    if campaign is None:
        raise ValueError("Campaign was not found")
    target_states = {str(value).strip().upper() for value in (run.campaign_target_states_json or campaign.target_states_json or []) if str(value).strip()}
    records = db.query(ProspectRecord).filter(
        ProspectRecord.run_id == run_id,
        ProspectRecord.status == "PASSED",
    ).order_by(ProspectRecord.raw_row_num).all()
    reason_breakdown: dict[str, int] = {}
    suppressed_count = 0
    for record in records:
        record_values = _record_values(record)
        list_reasons = find_suppression_reasons(
            db,
            record_values,
            partner_id=partner_id,
            reference_version_ids=run.reference_version_ids or {},
        )
        configured_reasons = find_configured_exclusions(
            db,
            record_values,
            ruleset_version_id=run.ruleset_version_id,
            product_code=campaign.product_code,
            as_of=run.received_date,
        )
        state = str(record_values.get("state") or "").strip().upper()
        campaign_state_reasons = ["SUPP_CAMPAIGN_STATE_OUTSIDE_TARGET"] if target_states and state not in target_states else []
        reasons = list_reasons + campaign_state_reasons + [reason for reason, _ in configured_reasons]
        rule_ids = [rule_id for _, rule_id in configured_reasons]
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
            suppression_rule_id=rule_ids[0] if rule_ids else None,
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
    db.flush()
    evaluate_run_tolerances(db, run_id=run_id)
    run.current_step = "SUPPRESSION"
    if run.status == "QUEUED":
        run.status = "RUNNING"
    return summary
