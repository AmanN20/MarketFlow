from uuid import uuid4

from fastapi.testclient import TestClient

from app.db.models import Campaign, Partner, RulesetVersion, Run
from app.db.session import SessionLocal
from app.main import app


def _login(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "ops@marketflow.local", "password": "MarketFlow!2026"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_failed_run_retry_is_queued_from_last_checkpoint(monkeypatch) -> None:
    db = SessionLocal()
    run_id = str(uuid4())
    queued: list[str] = []
    try:
        partner = db.query(Partner).filter(Partner.is_active.is_(True)).order_by(Partner.id).first()
        assert partner is not None
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).order_by(Campaign.id).first()
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.is_active.is_(True)).order_by(RulesetVersion.id.desc()).first()
        assert campaign is not None and ruleset is not None
        db.add(Run(
            id=run_id,
            partner_id=partner.id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            status="FAILED",
            current_step="VALIDATION",
            failure_reason="temporary worker failure",
            raw_file_name="retry.csv",
            raw_file_uri=f"raw/{run_id}.csv",
            raw_checksum_sha256="a" * 64,
        ))
        db.commit()

        monkeypatch.setattr("app.api.v1.runs.process_pipeline.delay", lambda value: queued.append(value))
        with TestClient(app) as client:
            response = client.post(f"/api/v1/runs/{run_id}/retry", headers=_login(client))

        assert response.status_code == 202, response.text
        assert response.json()["status"] == "QUEUED"
        assert response.json()["current_step"] == "VALIDATION"
        assert queued == [run_id]

        refreshed = db.query(Run).filter(Run.id == run_id).one()
        assert refreshed.status == "QUEUED"
        assert refreshed.failure_reason is None
    finally:
        db.query(Run).filter(Run.id == run_id).delete(synchronize_session=False)
        db.commit()
        db.close()
