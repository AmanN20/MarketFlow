import base64
import uuid
from unittest.mock import Mock

import httpx

from fastapi.testclient import TestClient

from app.db.models import Campaign, Partner, ProspectRecord, RulesetVersion, Run, RunStepMetric, ToleranceRule
from app.db.session import SessionLocal
from app.main import app
from app.api.v1.runs import describe_reason
from app.core.config import settings
from app.services.notifications import notify_run_event
from app.services.storage import storage_client


def _login(client: TestClient, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/login", json={"email": email, "password": "MarketFlow!2026"}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_partner_pdf_and_confirmation(monkeypatch):
    monkeypatch.setattr(settings, "sendgrid_sender_email", "sender@example.com")
    monkeypatch.setattr(settings, "sendgrid_api_key", "local-test")
    monkeypatch.setattr(settings, "notification_webhook_url", "")
    transport = Mock(return_value=httpx.Response(202))
    monkeypatch.setattr("app.services.report_email.httpx.post", transport)
    with SessionLocal() as db:
        partner = Partner(code=uuid.uuid4().hex[:12], name="Report partner",
                          contacts_json={"primary_email": "reports@example.com"})
        db.add(partner)
        db.flush()
        campaign = Campaign(partner_id=partner.id, name="Report campaign", product_code="LIFE",
                            max_mail_quantity=50, control_group_pct=0, drop_date="2026-12-31")
        db.add(campaign)
        db.flush()
        run = Run(partner_id=partner.id, campaign_id=campaign.id,
                  ruleset_version_id=db.query(RulesetVersion).first().id,
                  raw_file_name="report.csv", raw_file_uri="raw/report.csv",
                  raw_checksum_sha256=uuid.uuid4().hex * 2, status="COMPLETED")
        db.add(run)
        db.flush()
        run_id = run.id
        notify_run_event(db, run, "RUN_COMPLETED")
        db.commit()
        pdf = storage_client.get_bytes(f"runs/{run_id}/report-COMPLETED.pdf")
        assert pdf.startswith(b"%PDF-")
        transport.assert_not_called()

    with TestClient(app) as client:
        admin = _login(client, "admin@marketflow.local")
        viewer = _login(client, "viewer@marketflow.local")
        url = f"/api/v1/runs/{run_id}/report"
        assert client.get(url + ".pdf", headers=admin).content == pdf
        assert client.get(url + ".pdf", headers=viewer).status_code == 403
        confirmation = {"status": "COMPLETED", "recipient": "other@example.com"}
        assert client.post(url + "/email", headers=admin, json=confirmation).status_code == 409
        transport.assert_not_called()
        confirmation["recipient"] = "reports@example.com"
        assert client.post(url + "/email", headers=admin, json=confirmation).status_code == 202
        transport.assert_called_once()
        payload = transport.call_args.kwargs["json"]
        assert payload["personalizations"] == [{"to": [{"email": "reports@example.com"}]}]
        assert base64.b64decode(payload["attachments"][0]["content"]) == pdf


def test_run_report_reconciles_outputs_and_reason_breakdown() -> None:
    db = SessionLocal()
    run_id = str(uuid.uuid4())
    try:
        partner = db.query(Partner).join(Campaign, Campaign.partner_id == Partner.id).order_by(Partner.id).first()
        assert partner is not None
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).first()
        assert campaign is not None
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED").first()
        assert ruleset is not None
        db.add(
            Run(
                id=run_id,
                partner_id=partner.id,
                campaign_id=campaign.id,
                ruleset_version_id=ruleset.id,
                raw_file_name="report.csv",
                raw_file_uri="raw/report.csv",
                raw_checksum_sha256=uuid.uuid4().hex + uuid.uuid4().hex[:32],
                status="COMPLETED",
            )
        )
        db.flush()
        db.add(
            RunStepMetric(
                run_id=run_id,
                step_name="INTAKE",
                in_count=4,
                passed_count=4,
            )
        )
        for row, status, step, reason in (
            (1, "MAILED", "SELECTION", None),
            (2, "REJECTED", "VALIDATION", "VAL_INVALID_ZIP"),
            (3, "SUPPRESSED", "SUPPRESSION", "SUPP_DECEASED"),
            (4, "OVER_CAP", "SELECTION", "SELECTION_OVER_CAP"),
        ):
            db.add(
                ProspectRecord(
                    id=str(uuid.uuid4()),
                    run_id=run_id,
                    partner_id=partner.id,
                    raw_row_num=row,
                    status=status,
                    final_step=step,
                    reason_code=reason,
                    reason_codes_json=[reason] if reason else [],
                    match_key=f"report-{row}",
                )
            )
        db.commit()

        with TestClient(app) as client:
            response = client.get(
                f"/api/v1/runs/{run_id}/report",
                headers=_login(client, "admin@marketflow.local"),
            )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["raw_in"] == 4
        assert body["final_mail_count"] == 1
        assert body["reject_count"] == 3
        assert body["pending_count"] == 0
        assert body["output_ready"] is True
        assert body["reconciliation"] == {"expected_reject_count": 3, "reconciled": True}
        assert body["rejects_by_step_and_reason"] == {
            "VALIDATION": {"VAL_INVALID_ZIP": 1},
            "SUPPRESSION": {"SUPP_DECEASED": 1},
            "SELECTION": {"SELECTION_OVER_CAP": 1},
        }
        assert "first_name" not in body
        assert "address_1" not in body

        with TestClient(app) as client:
            response = client.get(
                f"/api/v1/runs/{run_id}/records",
                headers=_login(client, "admin@marketflow.local"),
            )
        assert response.status_code == 200, response.text
        assert [record["input_row"] for record in response.json()["records"]] == [2, 3, 4, 5]
    finally:
        db.close()


def test_paused_run_reports_pending_records_and_no_final_reconciliation() -> None:
    db = SessionLocal()
    run_id = str(uuid.uuid4())
    try:
        campaign = db.query(Campaign).order_by(Campaign.id).first()
        rule = db.query(ToleranceRule).filter(ToleranceRule.step_name == "VALIDATION", ToleranceRule.metric_name == "reject_rate", ToleranceRule.partner_id.is_(None)).order_by(ToleranceRule.id.desc()).first()
        assert campaign is not None and rule is not None
        db.add(Run(
            id=run_id,
            partner_id=campaign.partner_id,
            campaign_id=campaign.id,
            ruleset_version_id=rule.ruleset_version_id,
            raw_file_name="paused-report.csv",
            raw_file_uri="raw/paused-report.csv",
            raw_checksum_sha256="f" * 64,
            status="NEEDS_REVIEW",
            current_step="VALIDATION",
        ))
        db.flush()
        db.add(RunStepMetric(run_id=run_id, step_name="INTAKE", in_count=15, passed_count=15))
        db.add(RunStepMetric(run_id=run_id, step_name="VALIDATION", in_count=15, passed_count=12, rejected_count=3, tolerance_status="STOP"))
        for row in range(15):
            failed = row >= 12
            db.add(ProspectRecord(
                id=str(uuid.uuid4()),
                run_id=run_id,
                partner_id=campaign.partner_id,
                raw_row_num=row,
                status="FAILED_VALIDATION" if failed else "PASSED",
                final_step="VALIDATION",
                reason_code="VAL_INVALID_ZIP" if failed else None,
            ))
        db.commit()

        with TestClient(app) as client:
            headers = _login(client, "admin@marketflow.local")
            report_response = client.get(f"/api/v1/runs/{run_id}/report", headers=headers)
            metrics_response = client.get(f"/api/v1/runs/{run_id}/metrics", headers=headers)
            runs_response = client.get("/api/v1/runs", headers=headers)
        assert report_response.status_code == 200, report_response.text
        assert metrics_response.status_code == 200, metrics_response.text
        assert runs_response.status_code == 200, runs_response.text
        report = report_response.json()
        assert report["raw_in"] == 15
        assert report["final_mail_count"] == 0
        assert report["reject_count"] == 3
        assert report["pending_count"] == 12
        assert report["output_ready"] is False
        assert report["reconciliation"] == {"expected_reject_count": None, "reconciled": None}
        assert report["rejects_by_step_and_reason"] == {"VALIDATION": {"VAL_INVALID_ZIP": 3}}
        validation = next(metric for metric in metrics_response.json()["metrics"] if metric["step_name"] == "VALIDATION")
        assert validation["rate_pct"] == 20.0
        assert validation["stop_threshold_pct"] == rule.stop_threshold_pct
        listed = next(item for item in runs_response.json() if item["run_id"] == run_id)
        assert listed["counts"] == {"input": 15, "mail": 0, "rejected": 3, "pending": 12}
    finally:
        db.close()


def test_missing_field_reason_uses_stored_zip_code() -> None:
    values = {
        "first_name": None,
        "last_name": "NoFirstName",
        "address_1": "77 Pine Street",
        "city": "Chicago",
        "state": "IL",
        "zip_code": "60614",
    }
    reason = describe_reason("VAL_MISSING_FIELD", values)
    assert "`first_name`" in reason
    assert "`zip`" not in reason
    assert "active partner layout" not in reason
