import uuid

from fastapi.testclient import TestClient

from app.db.models import Campaign, Partner, ProspectRecord, RecordLineage, RulesetVersion, Run, User
from app.db.session import SessionLocal
from app.main import app


def _login(client: TestClient, email: str) -> dict:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": "MarketFlow!2026"})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_lineage_query_returns_stage_snapshots_and_masks_analyst_pii() -> None:
    db = SessionLocal()
    run_id = str(uuid.uuid4())
    record_id = str(uuid.uuid4())
    try:
        analyst = db.query(User).filter(User.email == "analyst@marketflow.local").first()
        assert analyst is not None and analyst.partner_ids
        partner = db.query(Partner).join(Campaign, Campaign.partner_id == Partner.id).filter(Partner.id == analyst.partner_ids[0]).first()
        assert partner is not None
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).first()
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED").first()
        assert campaign is not None and ruleset is not None
        db.add(Run(
            id=run_id,
            partner_id=partner.id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            reference_version_ids={"CASS": 1, "NCOA": 1},
            raw_file_name="lineage-test.csv",
            raw_file_uri="raw/lineage-test.csv",
            raw_checksum_sha256=uuid.uuid4().hex + uuid.uuid4().hex[:32],
            status="COMPLETED",
        ))
        db.flush()
        db.add(ProspectRecord(
            id=record_id,
            run_id=run_id,
            partner_id=partner.id,
            raw_row_num=7,
            status="SUPPRESSED",
            final_step="SUPPRESSION",
            reason_code="SUPP_DECEASED",
            reason_codes_json=["SUPP_DECEASED"],
            match_key="lineage-test-key",
            first_name="Jane",
            last_name="Doe",
            address_1="123 MAIN ST",
            city="Chicago",
            state="IL",
            zip_code="60601",
        ))
        db.add(RecordLineage(
            record_id=record_id,
            run_id=run_id,
            step_name="NCOA",
            status="CHANGED",
            before_snapshot_json={"address_1": "123 OLD ST", "zip_code": "60601"},
            after_snapshot_json={"address_1": "123 NEW ST", "zip_code": "60602"},
        ))
        db.commit()

        with TestClient(app) as client:
            response = client.get("/api/v1/lineage", params={"file_name": "lineage-test.csv"}, headers=_login(client, "analyst@marketflow.local"))

        assert response.status_code == 200, response.text
        body = response.json()
        result = body["records"][0]
        assert result["record_id"] == record_id
        assert result["input_row"] == 8
        assert result["run"]["raw_file_name"] == "lineage-test.csv"
        assert result["lineage"][0]["step"] == "NCOA"
        assert result["lineage"][0]["before"]["address_1"] == "[MASKED]"
        assert result["values"]["first_name"] == "[MASKED]"
        assert result["values"]["city"] == "[MASKED]"
    finally:
        db.close()
