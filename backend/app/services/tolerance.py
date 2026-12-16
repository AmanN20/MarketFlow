"""Configuration-driven step counts and tolerance evaluation."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import ApprovalRequest, PipelineVersion, Run, RunPipeline, RunStepMetric, ToleranceRule
from app.services.pipelines import skipped_steps, stage_settings
from app.services.rulesets import published_ruleset_section_for


@dataclass(frozen=True)
class ToleranceResult:
    step_name: str
    metric_name: str
    in_count: int
    passed_count: int
    changed_count: int
    rejected_count: int
    rate_pct: float
    tolerance_status: str
    warn_threshold_pct: float | None
    stop_threshold_pct: float | None
    tolerance_rule_id: int | None


def metric_rate_pct(metric: RunStepMetric, metric_name: str) -> float:
    if metric.in_count <= 0:
        return 0.0
    metric_name = metric_name.strip().lower()
    if metric_name == "reject_rate":
        numerator = metric.rejected_count
    elif metric_name == "change_rate":
        numerator = metric.changed_count
    else:
        raise ValueError(f"Unsupported tolerance metric: {metric_name}")
    return round((numerator / metric.in_count) * 100, 4)


def tolerance_rule_for(db: Session, run: Run, metric: RunStepMetric) -> ToleranceRule | None:
    metric_name = metric.metric_name.strip().lower()
    step_name = metric.step_name.strip().upper()
    binding = db.get(RunPipeline, run.id)
    pipeline = db.get(PipelineVersion, binding.version_id) if binding else None
    pipeline_settings = stage_settings(db, pipeline) if pipeline else {}
    tolerance_settings = pipeline_settings.get("TOLERANCE", {})
    validation_settings = pipeline_settings.get("VALIDATION", {})
    validation_active = pipeline is None or (
        "VALIDATION" in pipeline.steps and "VALIDATION" not in skipped_steps(db, pipeline)
    )
    step_override = pipeline_settings.get(step_name, {}).get("threshold_ruleset_id")
    selected_ruleset_id = step_override if not validation_active else None
    selected_ruleset_id = selected_ruleset_id or (
        run.tolerance_ruleset_version_id
        or validation_settings.get("threshold_ruleset_id")
        or tolerance_settings.get("ruleset_id")
    )
    if selected_ruleset_id is None:
        selected_ruleset = published_ruleset_section_for(db, "TOLERANCE", run.partner_id)
        selected_ruleset_id = selected_ruleset.id if selected_ruleset else run.ruleset_version_id
    ruleset_version_id = selected_ruleset_id
    partner_rule = db.query(ToleranceRule).filter(
        ToleranceRule.ruleset_version_id == ruleset_version_id,
        ToleranceRule.partner_id == run.partner_id,
        func.upper(ToleranceRule.step_name) == step_name,
        func.lower(ToleranceRule.metric_name) == metric_name,
    ).order_by(ToleranceRule.id.desc()).first()
    if partner_rule:
        return partner_rule
    global_rule = db.query(ToleranceRule).filter(
        ToleranceRule.ruleset_version_id == ruleset_version_id,
        ToleranceRule.partner_id.is_(None),
        func.upper(ToleranceRule.step_name) == step_name,
        func.lower(ToleranceRule.metric_name) == metric_name,
    ).order_by(ToleranceRule.id.desc()).first()
    if global_rule or selected_ruleset_id:
        return global_rule
    # A pinned threshold version is authoritative. Without one, keep legacy
    # runs using their baseline ruleset's partner/global tolerance rows.
    return None


def displayed_tolerance_status(rule: ToleranceRule | None, metric: RunStepMetric) -> str:
    """Distinguish an absent threshold from a passed tolerance check."""
    if rule is not None:
        rate = metric_rate_pct(metric, rule.metric_name)
        if rate > rule.stop_threshold_pct:
            return "STOP"
        if rate > rule.warn_threshold_pct:
            return "WARN"
        return "OK"
    if metric.rejected_count > 0 and metric.step_name != "OUTPUT":
        return "NOT_CONFIGURED"
    return "N/A"


def evaluate_run_tolerances(db: Session, *, run_id: str) -> list[ToleranceResult]:
    """Evaluate all stored step metrics using the run's pinned configuration."""
    run = db.query(Run).filter(Run.id == run_id).first()
    if run is None:
        raise ValueError("Run was not found")
    results: list[ToleranceResult] = []
    metrics = db.query(RunStepMetric).filter(RunStepMetric.run_id == run_id).order_by(RunStepMetric.id).all()
    for metric in metrics:
        rule = tolerance_rule_for(db, run, metric)
        if rule is None:
            metric.tolerance_status = displayed_tolerance_status(None, metric)
            results.append(ToleranceResult(
                step_name=metric.step_name,
                metric_name=metric.metric_name,
                in_count=metric.in_count,
                passed_count=metric.passed_count,
                changed_count=metric.changed_count,
                rejected_count=metric.rejected_count,
                rate_pct=metric_rate_pct(metric, metric.metric_name),
                tolerance_status=metric.tolerance_status,
                warn_threshold_pct=None,
                stop_threshold_pct=None,
                tolerance_rule_id=None,
            ))
            continue
        rate_pct = metric_rate_pct(metric, rule.metric_name)
        if rate_pct > rule.stop_threshold_pct:
            status = "STOP"
        elif rate_pct > rule.warn_threshold_pct:
            status = "WARN"
        else:
            status = "OK"
        metric.tolerance_status = status
        results.append(ToleranceResult(
            step_name=metric.step_name,
            metric_name=metric.metric_name,
            in_count=metric.in_count,
            passed_count=metric.passed_count,
            changed_count=metric.changed_count,
            rejected_count=metric.rejected_count,
            rate_pct=rate_pct,
            tolerance_status=status,
            warn_threshold_pct=rule.warn_threshold_pct,
            stop_threshold_pct=rule.stop_threshold_pct,
            tolerance_rule_id=rule.id,
        ))
    breaches = [result for result in results if result.tolerance_status == "STOP"]
    approved = set()
    if breaches:
        decisions = db.query(ApprovalRequest.payload_json).filter_by(
            entity_type="RUN_OVERRIDE", entity_id=run.id, status="APPROVED")
        approved = {payload.get("stop_step") for (payload,) in decisions
                    if payload and payload.get("requested_decision") == "APPROVE"}
    stop_result = next((result for result in breaches if result.step_name not in approved), None)
    if stop_result and run.status not in {"REJECTED_BY_USER", "COMPLETED"}:
        run.status = "NEEDS_REVIEW"
        run.current_step = stop_result.step_name
    return results


def serialize_tolerance_result(result: ToleranceResult) -> dict:
    return {
        "step_name": result.step_name,
        "metric_name": result.metric_name,
        "in_count": result.in_count,
        "passed_count": result.passed_count,
        "changed_count": result.changed_count,
        "rejected_count": result.rejected_count,
        "rate_pct": result.rate_pct,
        "tolerance_status": result.tolerance_status,
        "warn_threshold_pct": result.warn_threshold_pct,
        "stop_threshold_pct": result.stop_threshold_pct,
        "tolerance_rule_id": result.tolerance_rule_id,
    }
