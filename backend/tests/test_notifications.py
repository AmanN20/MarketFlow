import uuid

from fastapi.testclient import TestClient

from app.db.models import Campaign, Notification, Partner, RulesetVersion, Run
from app.db.session import SessionLocal
from app.main import app
from app.services.notifications import notify_run_event


def _login(client: TestClient, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/login", json={"email": email, "password": "MarketFlow!2026"}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_run_notifications_are_idempotent_and_pii_free() -> None:
    db = SessionLocal()
    try:
        partner = db.query(Partner).filter(Partner.code == "FIRST_MIDWEST_BANK").first()
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).first()
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED").first()
        run = Run(
            id=str(uuid.uuid4()),
            partner_id=partner.id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            raw_file_name="notification.csv",
            raw_file_uri="raw/notification.csv",
            raw_checksum_sha256=uuid.uuid4().hex + uuid.uuid4().hex[:32],
            status="COMPLETED",
        )
        db.add(run)
        db.flush()
        notify_run_event(db, run, "RUN_COMPLETED")
        db.commit()
        first_count = (
            db.query(Notification)
            .filter(Notification.run_id == run.id, Notification.channel == "IN_APP")
            .count()
        )
        notify_run_event(db, run, "RUN_COMPLETED")
        db.commit()

        notifications = (
            db.query(Notification)
            .filter(Notification.run_id == run.id, Notification.channel == "IN_APP")
            .all()
        )
        assert len(notifications) == first_count
        assert first_count >= 4  # Admin, Data Operations, and the two seeded scoped partner users
        assert all("first_name" not in item.payload_json for item in notifications)
        assert all("last_name" not in item.payload_json for item in notifications)
    finally:
        db.close()


def test_notification_history_obeys_partner_scope() -> None:
    db = SessionLocal()
    try:
        partner = db.query(Partner).filter(Partner.code == "HARBOR_CREDIT_UNION").first()
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).first()
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED").first()
        run = Run(
            id=str(uuid.uuid4()),
            partner_id=partner.id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            raw_file_name="scoped-notification.csv",
            raw_file_uri="raw/scoped-notification.csv",
            raw_checksum_sha256=uuid.uuid4().hex + uuid.uuid4().hex[:32],
            status="FAILED",
        )
        db.add(run)
        db.flush()
        notify_run_event(db, run, "RUN_FAILED")
        db.commit()
    finally:
        db.close()

    with TestClient(app) as client:
        response = client.get(
            "/api/v1/notifications", headers=_login(client, "analyst@marketflow.local")
        )
        assert response.status_code == 200, response.text
        assert all(item["partner_id"] == 1 for item in response.json())
