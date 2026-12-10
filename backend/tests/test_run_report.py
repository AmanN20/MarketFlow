import uuid

from fastapi.testclient import TestClient

from app.db.models import Campaign, Partner, ProspectRecord, RulesetVersion, Run, RunStepMetric
from app.db.session import SessionLocal
from app.main import app


def _login(client: TestClient, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/login", json={"email": email, "password": "MarketFlow!2026"}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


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
        assert body["reconciliation"] == {"expected_reject_count": 3, "reconciled": True}
        assert body["rejects_by_step_and_reason"] == {
            "VALIDATION": {"VAL_INVALID_ZIP": 1},
            "SUPPRESSION": {"SUPP_DECEASED": 1},
            "SELECTION": {"SELECTION_OVER_CAP": 1},
        }
        assert "first_name" not in body
        assert "address_1" not in body
    finally:
        db.close()
