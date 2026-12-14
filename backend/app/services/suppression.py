"""Deterministic suppression lookups and pipeline persistence."""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping
from datetime import date

from sqlalchemy.orm import Session
from sqlalchemy import false

from app.db.models import Campaign, ClientSuppressionRecord, DeceasedRecord, DoNotMailRecord, InactiveBankCustomer, Policyholder, PriorResponder, ProspectRecord, RecordLineage, ReferenceVersion, Run, RunStepMetric, SuppressionRule
from app.services.reference_scope import pinned_keys_for
from app.services.tolerance import evaluate_run_tolerances


@dataclass(frozen=True)
class SuppressionSummary:
    in_count: int
    passed_count: int
    suppressed_count: int
    reason_breakdown: dict[str, int]


@dataclass(frozen=True)
class ClientSuppressionSummary:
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
    product_code: str | None = None,
    matched_reference_versions: dict[str, list[int]] | None = None,
) -> list[str]:
    """Return every matching exclusion reason without deleting the input record.

    A historical run supplies its pinned reference versions so replay and
    retry use the same suppression data that was selected at intake. When no
    versions are supplied, standalone callers retain the active-list behavior.
    """
    match_key = build_match_key(record)
    reasons: list[str] = []
    pinned = reference_version_ids or {}
    product_code = product_code.strip().upper() if product_code else None

    def version_filter(model, ref_type: str):
        if reference_version_ids is not None:
            keys = pinned_keys_for(ref_type, product_code, pinned)
            version_ids = [int(pinned[key]) for key in keys if pinned.get(key) is not None]
            return model.reference_version_id.in_(version_ids) if version_ids else false()
        scoped_versions = db.query(ReferenceVersion.id).filter(
            ReferenceVersion.ref_type == ref_type,
            ReferenceVersion.status == "PUBLISHED",
            ReferenceVersion.is_active.is_(True),
            (ReferenceVersion.product_code.is_(None) | (ReferenceVersion.product_code == product_code)) if product_code else ReferenceVersion.product_code.is_(None),
        )
        return model.reference_version_id.in_(scoped_versions)

    def record_matches(query, reason: str) -> bool:
        versions = sorted({version_id for (version_id,) in query.all()})
        if versions and matched_reference_versions is not None:
            matched_reference_versions[reason] = versions
        return bool(versions)

    if record_matches(db.query(DeceasedRecord.reference_version_id).filter(DeceasedRecord.match_key == match_key, version_filter(DeceasedRecord, "DECEASED")), "SUPP_DECEASED"):
        reasons.append("SUPP_DECEASED")
    if record_matches(db.query(DoNotMailRecord.reference_version_id).filter(DoNotMailRecord.match_key == match_key, version_filter(DoNotMailRecord, "DO_NOT_MAIL")), "SUPP_DO_NOT_MAIL"):
        reasons.append("SUPP_DO_NOT_MAIL")
    policyholder_query = db.query(Policyholder.reference_version_id).filter(Policyholder.match_key == match_key, version_filter(Policyholder, "POLICYHOLDERS"))
    if partner_id is not None:
        policyholder_query = policyholder_query.filter((Policyholder.partner_id == partner_id) | (Policyholder.partner_id.is_(None)))
    if record_matches(policyholder_query, "SUPP_EXISTING_POLICYHOLDER"):
        reasons.append("SUPP_EXISTING_POLICYHOLDER")
    inactive_query = db.query(InactiveBankCustomer.reference_version_id).filter(InactiveBankCustomer.match_key == match_key, version_filter(InactiveBankCustomer, "INACTIVE_BANK_CUSTOMERS"))
    if partner_id is not None:
        inactive_query = inactive_query.filter((InactiveBankCustomer.partner_id == partner_id) | (InactiveBankCustomer.partner_id.is_(None)))
    if record_matches(inactive_query, "SUPP_INACTIVE_BANK_CUSTOMER"):
        reasons.append("SUPP_INACTIVE_BANK_CUSTOMER")
    if record_matches(db.query(PriorResponder.reference_version_id).filter(PriorResponder.match_key == match_key, version_filter(PriorResponder, "PRIOR_RESPONDERS")), "SUPP_PRIOR_RESPONDER"):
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
    records = db.query(ProspectRecord).filter(
        ProspectRecord.run_id == run_id,
        ProspectRecord.status == "PASSED",
    ).order_by(ProspectRecord.raw_row_num).all()
    reason_breakdown: dict[str, int] = {}
    suppressed_count = 0
    for record in records:
        record_values = _record_values(record)
        matched_versions: dict[str, list[int]] = {}
        list_reasons = find_suppression_reasons(
            db,
            record_values,
            partner_id=partner_id,
            reference_version_ids=run.reference_version_ids or {},
            product_code=run.product_code or campaign.product_code,
            matched_reference_versions=matched_versions,
        )
        configured_reasons = find_configured_exclusions(
            db,
            record_values,
            ruleset_version_id=run.ruleset_version_id,
            product_code=run.product_code or campaign.product_code,
            as_of=run.received_date,
        )
        reasons = list_reasons + [reason for reason, _ in configured_reasons]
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
            after_snapshot_json={"status": lineage_status, "suppression_reasons": reasons, "matched_reference_version_ids": matched_versions},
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


def suppress_client_records(db: Session, *, run_id: str, partner_id: int) -> ClientSuppressionSummary:
    """Apply only the partner-owned, pipeline-selected opt-out/JIT datasets."""
    existing_metric = db.query(RunStepMetric).filter_by(run_id=run_id, step_name="CLIENT_SUPPRESSION").first()
    if existing_metric:
        return ClientSuppressionSummary(
            in_count=existing_metric.in_count,
            passed_count=existing_metric.passed_count,
            suppressed_count=existing_metric.rejected_count,
            reason_breakdown=existing_metric.reason_breakdown_json or {},
        )

    run = db.query(Run).filter(Run.id == run_id, Run.partner_id == partner_id).first()
    if run is None:
        raise ValueError("Run was not found")
    pinned = run.reference_version_ids or {}
    selected_ids = [
        int(pinned[key]) for key in pinned_keys_for("CLIENT_SUPPRESSION", run.product_code, pinned)
        if pinned.get(key) is not None
    ]
    records = db.query(ProspectRecord).filter(
        ProspectRecord.run_id == run_id, ProspectRecord.status == "PASSED",
    ).order_by(ProspectRecord.raw_row_num).all()
    matched_versions: dict[str, list[int]] = {}
    suppressed_count = 0
    if selected_ids:
        for record in records:
            record_match_key = build_match_key(_record_values(record))
            matches = sorted({version_id for (version_id,) in db.query(ClientSuppressionRecord.reference_version_id).filter(
                ClientSuppressionRecord.partner_id == partner_id,
                ClientSuppressionRecord.reference_version_id.in_(selected_ids),
                ClientSuppressionRecord.match_key == record_match_key,
                ClientSuppressionRecord.is_active.is_(True),
            ).all()})
            reason = "SUPP_CLIENT_OPTOUT" if matches else None
            if reason:
                suppressed_count += 1
                record.status = "SUPPRESSED"
                record.final_step = "CLIENT_SUPPRESSION"
                record.reason_code = reason
                record.reason_codes_json = list(dict.fromkeys([*(record.reason_codes_json or []), reason]))
                matched_versions[record.id] = matches
            db.add(RecordLineage(
                record_id=record.id,
                run_id=run_id,
                step_name="CLIENT_SUPPRESSION",
                status=record.status,
                reason_code=reason,
                reason_codes_json=[reason] if reason else [],
                before_snapshot_json={"status": "PASSED"},
                after_snapshot_json={
                    "status": record.status,
                    "matched_reference_version_ids": matched_versions.get(record.id, []),
                },
            ))
    else:
        for record in records:
            db.add(RecordLineage(
                record_id=record.id,
                run_id=run_id,
                step_name="CLIENT_SUPPRESSION",
                status=record.status,
                before_snapshot_json={"status": record.status},
                after_snapshot_json={"status": record.status, "matched_reference_version_ids": []},
            ))

    summary = ClientSuppressionSummary(
        in_count=len(records),
        passed_count=len(records) - suppressed_count,
        suppressed_count=suppressed_count,
        reason_breakdown={"SUPP_CLIENT_OPTOUT": suppressed_count} if suppressed_count else {},
    )
    db.add(RunStepMetric(
        run_id=run_id,
        step_name="CLIENT_SUPPRESSION",
        in_count=summary.in_count,
        passed_count=summary.passed_count,
        changed_count=0,
        rejected_count=summary.suppressed_count,
        tolerance_status="OK",
        reason_breakdown_json=summary.reason_breakdown,
    ))
    db.flush()
    evaluate_run_tolerances(db, run_id=run_id)
    run.current_step = "CLIENT_SUPPRESSION"
    if run.status == "QUEUED":
        run.status = "RUNNING"
    return summary
