from datetime import date
import uuid

from fastapi.testclient import TestClient

from app.db.models import Campaign, Partner, RulesetVersion, Run, RunStepMetric
from app.db.session import SessionLocal
from app.main import app


def _login(client: TestClient, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/login", json={"email": email, "password": "MarketFlow!2026"}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_partner_trends_returns_step_rates_and_filters() -> None:
    db = SessionLocal()
    run_id = str(uuid.uuid4())
    try:
        partner = db.query(Partner).filter(Partner.code == "HARBOR_CREDIT_UNION").first()
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).first()
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED").first()
        db.add(
            Run(
                id=run_id,
                partner_id=partner.id,
                campaign_id=campaign.id,
                ruleset_version_id=ruleset.id,
                raw_file_name="trend.csv",
                raw_file_uri="raw/trend.csv",
                raw_checksum_sha256=uuid.uuid4().hex + uuid.uuid4().hex[:32],
                received_date="2026-12-01",
                status="COMPLETED",
            )
        )
        db.flush()
        db.add_all(
            [
                RunStepMetric(
                    run_id=run_id,
                    step_name="VALIDATION",
                    in_count=100,
                    passed_count=90,
                    rejected_count=10,
                ),
                RunStepMetric(
                    run_id=run_id, step_name="CASS", in_count=90, passed_count=81, rejected_count=9
                ),
                RunStepMetric(
                    run_id=run_id,
                    step_name="NCOA",
                    metric_name="change_rate",
                    in_count=81,
                    passed_count=81,
                    changed_count=8,
                ),
                RunStepMetric(
                    run_id=run_id,
                    step_name="DEDUPLICATION",
                    in_count=81,
                    passed_count=75,
                    rejected_count=6,
                    tolerance_status="WARN",
                ),
                RunStepMetric(
                    run_id=run_id,
                    step_name="SUPPRESSION",
                    in_count=75,
                    passed_count=70,
                    rejected_count=5,
                ),
            ]
        )
        db.commit()

        with TestClient(app) as client:
            response = client.get(
                "/api/v1/analytics/partner-trends?partner_id=2&date_from=2026-12-01&date_to=2026-12-31",
                headers=_login(client, "admin@marketflow.local"),
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["steps"] == ["VALIDATION", "CASS", "NCOA", "DEDUPLICATION", "SUPPRESSION"]
            point = body["partners"][0]["points"][0]
            assert point["metrics"]["VALIDATION"]["error_rate_pct"] == 10.0
            assert point["metrics"]["NCOA"]["error_rate_pct"] == 9.8765
            assert point["tolerance_breaches"] == ["DEDUPLICATION"]
            assert body["date_from"] == date(2026, 12, 1).isoformat()
    finally:
        db.close()


def test_scoped_analyst_cannot_request_another_partner_trends() -> None:
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/analytics/partner-trends?partner_id=2",
            headers=_login(client, "analyst@marketflow.local"),
        )
        assert response.status_code == 403
