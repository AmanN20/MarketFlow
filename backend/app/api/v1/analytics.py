"""Read-only partner quality and tolerance trend analytics."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, get_accessible_partner_ids, require_roles
from app.db.models import Partner, Run, RunStepMetric, User
from app.db.session import get_db


router = APIRouter(prefix="/api/v1/analytics", tags=["Analytics"])
TREND_STEPS = ("VALIDATION", "CASS", "NCOA", "DEDUPLICATION", "SUPPRESSION")


def _rate(metric: RunStepMetric) -> float:
    if metric.in_count <= 0:
        return 0.0
    numerator = (
        metric.changed_count
        if metric.metric_name.lower() == "change_rate"
        else metric.rejected_count
    )
    return round((numerator / metric.in_count) * 100, 4)


def _parse_date(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=f"{field_name} must use YYYY-MM-DD format"
        ) from exc


@router.get("/partner-trends")
def partner_trends(
    partner_id: int | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    user: User = Depends(require_roles("ADMIN", "DATA_OPS", "ANALYST", "READ_ONLY")),
    db: Session = Depends(get_db),
) -> dict:
    """Return one time-series point per partner and historical run without PII."""
    start = _parse_date(date_from, "date_from")
    end = _parse_date(date_to, "date_to")
    if start and end and start > end:
        raise HTTPException(status_code=400, detail="date_from cannot be after date_to")
    if partner_id is not None:
        enforce_partner_scope(user, partner_id)

    allowed = get_accessible_partner_ids(user)
    query = db.query(Run, Partner).join(Partner, Partner.id == Run.partner_id)
    if allowed is not None:
        query = (
            query.filter(Run.partner_id.in_(allowed))
            if allowed
            else query.filter(Run.id == "__none__")
        )
    if partner_id is not None:
        query = query.filter(Run.partner_id == partner_id)
    if start:
        query = query.filter(Run.received_date >= start)
    if end:
        query = query.filter(Run.received_date <= end)
    # Select the newest created runs first, including uploads with older received dates.
    # Present those selected runs chronologically in the trend graph.
    runs = query.order_by(Run.created_at.desc(), Run.id.desc()).limit(limit).all()
    runs.sort(key=lambda item: (item[0].received_date, item[0].created_at, item[0].id))

    run_ids = [run.id for run, _ in runs]
    metrics = (
        db.query(RunStepMetric).filter(RunStepMetric.run_id.in_(run_ids)).all() if run_ids else []
    )
    metrics_by_run: dict[str, list[RunStepMetric]] = {}
    for metric in metrics:
        metrics_by_run.setdefault(metric.run_id, []).append(metric)

    partner_rows: dict[int, dict] = {}
    for run, partner in runs:
        run_metrics = {
            metric.step_name: {
                "in_count": metric.in_count,
                "passed_count": metric.passed_count,
                "changed_count": metric.changed_count,
                "rejected_count": metric.rejected_count,
                "error_rate_pct": _rate(metric),
                "tolerance_status": metric.tolerance_status,
            }
            for metric in metrics_by_run.get(run.id, [])
            if metric.step_name in TREND_STEPS
        }
        breach_steps = [
            step
            for step, metric in run_metrics.items()
            if metric["tolerance_status"] in {"WARN", "STOP"}
        ]
        overall_rate = round(
            max((metric["error_rate_pct"] for metric in run_metrics.values()), default=0.0), 4
        )
        row = partner_rows.setdefault(
            partner.id,
            {
                "partner_id": partner.id,
                "partner_code": partner.code,
                "partner_name": partner.name,
                "points": [],
            },
        )
        row["points"].append(
            {
                "run_id": run.id,
                "received_date": run.received_date,
                "created_at": run.created_at.isoformat() if run.created_at else None,
                "status": run.status,
                "overall_error_rate_pct": overall_rate,
                "tolerance_breaches": breach_steps,
                "metrics": run_metrics,
            }
        )

    return {
        "steps": list(TREND_STEPS),
        "date_from": start,
        "date_to": end,
        "partners": list(partner_rows.values()),
    }
