import uuid

from fastapi.testclient import TestClient

from app.db.models import Campaign, Notification, Partner, RulesetVersion, Run, User, UserPartnerAccess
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
        partner = (
            db.query(Partner)
            .join(Campaign, Campaign.partner_id == Partner.id)
            .order_by(Partner.id)
            .first()
        )
        assert partner is not None
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).first()
        assert campaign is not None
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED").first()
        assert ruleset is not None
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
        expected_recipients = sum(
            1
            for user in db.query(User).filter(User.is_active.is_(True)).all()
            if user.role in {"ADMIN", "DATA_OPS"} or partner.id in user.partner_ids
        )
        assert first_count == expected_recipients
        assert all("first_name" not in item.payload_json for item in notifications)
        assert all("last_name" not in item.payload_json for item in notifications)
    finally:
        db.close()


def test_notification_history_obeys_partner_scope() -> None:
    db = SessionLocal()
    try:
        analyst = db.query(User).filter(User.email == "analyst@marketflow.local").first()
        assert analyst is not None
        allowed_ids = set(analyst.partner_ids)
        partner = db.query(Partner).filter(~Partner.id.in_(allowed_ids)).order_by(Partner.id).first()
        assert partner is not None
        partner_id = partner.id
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).first()
        assert campaign is not None
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED").first()
        assert ruleset is not None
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
        assert all(item["partner_id"] != partner_id for item in response.json())


def test_notifications_identify_each_authorized_partner_by_name_and_code() -> None:
    db = SessionLocal()
    expected: dict[str, tuple[int, str, str]] = {}
    try:
        analyst = db.query(User).filter(User.email == "analyst@marketflow.local").one()
        partners = db.query(Partner).filter(Partner.id.in_(db.query(Campaign.partner_id))).order_by(Partner.id).limit(2).all()
        assert len(partners) == 2
        if partners[1].id not in analyst.partner_ids:
            db.add(UserPartnerAccess(user_id=analyst.id, partner_id=partners[1].id))
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED").first()
        assert ruleset is not None
        for partner in partners:
            campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).first()
            run = Run(
                id=str(uuid.uuid4()), partner_id=partner.id, campaign_id=campaign.id,
                ruleset_version_id=ruleset.id, raw_file_name="partner-notification.csv",
                raw_file_uri="raw/partner-notification.csv",
                raw_checksum_sha256=uuid.uuid4().hex + uuid.uuid4().hex[:32],
                status="COMPLETED",
            )
            db.add(run)
            db.flush()
            db.add(Notification(
                user_id=analyst.id, run_id=run.id, partner_id=partner.id,
                event_key="RUN_COMPLETED:RUN", event_type="RUN_COMPLETED",
                channel="IN_APP", status="SENT", payload_json={},
            ))
            expected[run.id] = (partner.id, partner.name, partner.code)
        db.commit()
    finally:
        db.close()

    with TestClient(app) as client:
        response = client.get("/api/v1/notifications", headers=_login(client, "analyst@marketflow.local"))
        assert response.status_code == 200, response.text
        by_run = {item["run_id"]: item for item in response.json()}
        for run_id, (partner_id, partner_name, partner_code) in expected.items():
            assert by_run[run_id]["partner_name"] == partner_name
            assert by_run[run_id]["partner_code"] == partner_code
            assert by_run[run_id]["partner_id"] == partner_id


def test_all_required_run_events_are_persisted_without_pii() -> None:
    db = SessionLocal()
    try:
        partner = (
            db.query(Partner)
            .join(Campaign, Campaign.partner_id == Partner.id)
            .order_by(Partner.id)
            .first()
        )
        assert partner is not None
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).first()
        assert campaign is not None
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.status == "PUBLISHED").first()
        assert ruleset is not None
        run = Run(
            id=str(uuid.uuid4()),
            partner_id=partner.id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            raw_file_name="event-matrix.csv",
            raw_file_uri="raw/event-matrix.csv",
            raw_checksum_sha256=uuid.uuid4().hex + uuid.uuid4().hex[:32],
            status="NEEDS_REVIEW",
        )
        db.add(run)
        db.flush()
        event_types = {
            "RUN_COMPLETED",
            "RUN_FAILED",
            "TOLERANCE_WARNING",
            "NEEDS_REVIEW",
            "RUN_REJECTED",
        }
        for event_type in event_types:
            notify_run_event(db, run, event_type, step_name="VALIDATION" if event_type in {"TOLERANCE_WARNING", "NEEDS_REVIEW"} else None)
        db.commit()

        notifications = db.query(Notification).filter(Notification.run_id == run.id).all()
        assert {item.event_type for item in notifications} == event_types
        assert all("first_name" not in item.payload_json for item in notifications)
        assert all("last_name" not in item.payload_json for item in notifications)
        assert all("address" not in str(item.payload_json).lower() for item in notifications)
    finally:
        db.close()
