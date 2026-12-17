"""Partner-facing run summaries. Never include source rows or exception text."""
from datetime import timezone
from io import BytesIO

import structlog
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import Campaign, Partner, ProspectRecord, Run, RunStepMetric
from app.services.storage import storage_client

logger = structlog.get_logger()
OUTCOMES = {
    "COMPLETED": "Processing completed.",
    "FAILED": "Processing failed. Final output is unavailable.",
    "REJECTED_INTAKE": "The file did not pass intake checks. Processing did not start.",
    "REJECTED_BY_USER": "The run was declined during review. Final output is unavailable.",
}


def _render(db: Session, run: Run) -> bytes:
    partner = db.get(Partner, run.partner_id)
    campaign = db.get(Campaign, run.campaign_id)
    metrics = db.query(RunStepMetric).filter_by(run_id=run.id).order_by(RunStepMetric.id).all()
    counts = dict(db.query(ProspectRecord.status, func.count(ProspectRecord.id))
                  .filter_by(run_id=run.id).group_by(ProspectRecord.status).all())
    intake = next((m.in_count for m in metrics if m.step_name == "INTAKE"), None)
    total = intake if intake is not None else (sum(counts.values()) if counts else None)
    mailed = counts.get("MAILED", 0)
    excluded = sum(counts.values()) - mailed - counts.get("PASSED", 0)
    completed = run.status == "COMPLETED"
    alerts = sum(m.tolerance_status in {"WARN", "STOP"} for m in metrics)
    stream = BytesIO()
    pdf = Canvas(stream, pagesize=A4)
    pdf.setTitle(f"MarketFlow | Run {run.id}")
    ink, teal, muted = "#15332E", "#006953", "#47635D"

    def label(x, y, value, size=10, color=ink, bold=False, right=False):
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        pdf.setFillColor(color)
        draw = pdf.drawRightString if right else pdf.drawString
        draw(x, y, " ".join(str(value).split()))

    def header():
        label(40, 793, "MARKETFLOW    /    RUN REPORT", 11, teal, True)
        label(555, 793, run.status.replace("_", " "), 10, teal, True, True)
        label(40, 770, run.id, 9, muted)
        label(40, 30, "MarketFlow   /   Partner report", 9, muted)
        label(555, 30, f"Page {pdf.getPageNumber()}", 9, muted, right=True)

    header()
    label(40, 729, partner.name[:42], 18, ink, True)
    label(40, 706, f"Campaign {campaign.id}   /   {campaign.name[:55]}", 11)
    start = run.started_at or run.created_at
    label(40, 682, start.astimezone(timezone.utc).strftime("Run date   %d %b %Y   %H:%M UTC"), 10, muted)
    if run.completed_at and run.started_at:
        seconds = int((run.completed_at - run.started_at).total_seconds())
        label(555, 682, f"Duration   {seconds // 60}m {seconds % 60}s", right=True)
    label(40, 644, OUTCOMES[run.status], 12, ink, True)
    summary = f"{alerts} threshold alerts recorded." if alerts else "No threshold alerts recorded."
    if completed and total:
        summary = f"{mailed:,} of {total:,} input records selected for mail. " + summary
    if completed and total != mailed + excluded:
        summary += " Input and output counts need review."
    label(40, 623, summary, 10, muted)
    for i, (name, value) in enumerate([
        ("Input records", total), ("Excluded", excluded if counts else None),
        ("Final mail", mailed if completed else None),
    ]):
        x = 40 + i * 175
        pdf.setFillColor("#EAF4EF")
        pdf.roundRect(x, 535, 165, 65, 6, fill=1, stroke=0)
        label(x + 12, 579, name, 10, muted)
        label(x + 12, 551, f"{value:,}" if value is not None else "N/A", 17, teal, True)
    label(40, 515, "Exclusions include control groups and records above the campaign limit.", 9, muted)

    def table(y):
        for x, name in zip([40, 270, 340, 405, 475, 555],
                           ["Stage", "Input", "Passed", "Changed", "Rejected", "Check"]):
            label(x, y, name, 9, teal, True, x != 40)
        return y - 24

    y = table(477)
    if not metrics:
        label(40, y, "No stage results were recorded.", color=muted)
    for metric in metrics:
        if y < 65:
            pdf.showPage()
            header()
            y = table(730)
        pdf.setStrokeColor("#DBE7E2")
        pdf.line(40, y + 15, 555, y + 15)
        label(40, y, metric.step_name.replace("_", " ")[:31], 9)
        for x, n in zip([270, 340, 405, 475], [metric.in_count, metric.passed_count,
                                             metric.changed_count, metric.rejected_count]):
            label(x, y, f"{n:,}", 9, right=True)
        check = metric.tolerance_status
        label(555, y, "N/A" if check == "NOT_CONFIGURED" else check, 9,
              "#A13D14" if check in {"WARN", "STOP"} else teal, True, True)
        y -= 22
    pdf.save()
    return stream.getvalue()


def report_bytes(db: Session, run: Run, *, refresh=False) -> bytes:
    if run.status not in OUTCOMES or run.data_purged:
        raise ValueError("Run report unavailable")
    key = f"runs/{run.id}/report-{run.status}.pdf"
    if not refresh:
        try:
            return storage_client.get_bytes(key)
        except Exception:
            # Historical runs and previously unsuccessful writes may lack a PDF.
            pass
    data = _render(db, run)
    storage_client.put_bytes(key, data)
    return data


def prepare_report(db: Session, run: Run) -> None:
    """Keep PDF/storage errors from changing the outcome of a run."""
    try:
        with db.begin_nested():
            report_bytes(db, run, refresh=True)
    except Exception as exc:
        logger.warning("run_pdf_failed", run_id=run.id, error=type(exc).__name__)
