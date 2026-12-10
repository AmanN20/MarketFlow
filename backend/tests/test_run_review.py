from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.db.models import Campaign, Partner, RulesetVersion, Run, RunStepMetric, User
from app.db.session import SessionLocal
from app.main import app


def _login(client: TestClient, email: str) -> dict:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": "MarketFlow!2026"})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_data_ops_decision_requires_admin_checker_and_resumes_run() -> None:
    run_id = str(uuid4())
    db = SessionLocal()
    try:
        partner = db.query(Partner).filter(Partner.is_active.is_(True)).order_by(Partner.id).first()
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).order_by(Campaign.id).first() if partner else None
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.is_active.is_(True)).order_by(RulesetVersion.id.desc()).first()
        assert partner is not None and campaign is not None and ruleset is not None
        run = Run(
            id=run_id,
            partner_id=campaign.partner_id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            status="NEEDS_REVIEW",
            current_step="SUPPRESSION",
            raw_file_name="review.csv",
            raw_file_uri=f"raw/{run_id}.csv",
            raw_checksum_sha256="f" * 64,
        )
        db.add(run)
        db.flush()
        db.add(RunStepMetric(run_id=run.id, step_name="SUPPRESSION", metric_name="reject_rate", in_count=100, passed_count=80, rejected_count=20, tolerance_status="STOP"))
        db.commit()
    finally:
        db.close()

    with TestClient(app) as client:
        ops_headers = _login(client, "ops@marketflow.local")
        submitted = client.post(
            f"/api/v1/runs/{run_id}/decision",
            headers=ops_headers,
            json={"decision": "APPROVE", "comment": "Reviewed the synthetic stop breach and approved continuation."},
        )
        assert submitted.status_code == 201, submitted.text
        approval_id = submitted.json()["approval_id"]

        own_decision = client.post(
            f"/api/v1/runs/approvals/{approval_id}/decide",
            headers=ops_headers,
            json={"decision": "APPROVE", "comment": "Trying to decide my own request."},
        )
        assert own_decision.status_code == 403, own_decision.text

        admin_headers = _login(client, "admin@marketflow.local")
        approvals = client.get("/api/v1/runs/approvals", headers=admin_headers)
        assert approvals.status_code == 200, approvals.text
        assert any(item["id"] == approval_id for item in approvals.json())

        decided = client.post(
            f"/api/v1/runs/approvals/{approval_id}/decide",
            headers=admin_headers,
            json={"decision": "APPROVE", "comment": "Checker approved continuation."},
        )
        assert decided.status_code == 200, decided.text
        assert decided.json()["run_status"] == "RUNNING"

    db = SessionLocal()
    try:
        refreshed = db.query(Run).filter(Run.id == run_id).first()
        assert refreshed is not None
        assert refreshed.status == "RUNNING"
        assert refreshed.reviewed_by is not None
        assert refreshed.review_comment == "Checker approved continuation."
    finally:
        db.close()


@pytest.mark.parametrize("checker_decision, expected_run_status", [("APPROVE", "RUNNING"), ("REJECT", "NEEDS_REVIEW")])
def test_data_ops_can_decide_admin_submitted_request(checker_decision: str, expected_run_status: str) -> None:
    run_id = str(uuid4())
    db = SessionLocal()
    try:
        partner = db.query(Partner).filter(Partner.is_active.is_(True)).order_by(Partner.id).first()
        campaign = db.query(Campaign).filter(Campaign.partner_id == partner.id).order_by(Campaign.id).first() if partner else None
        ruleset = db.query(RulesetVersion).filter(RulesetVersion.is_active.is_(True)).order_by(RulesetVersion.id.desc()).first()
        assert partner is not None and campaign is not None and ruleset is not None
        db.add(Run(
            id=run_id,
            partner_id=partner.id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            status="NEEDS_REVIEW",
            current_step="SUPPRESSION",
            raw_file_name="admin-review.csv",
            raw_file_uri=f"raw/{run_id}.csv",
            raw_checksum_sha256="f" * 64,
        ))
        db.flush()
        db.add(RunStepMetric(run_id=run_id, step_name="SUPPRESSION", metric_name="reject_rate", in_count=100, passed_count=80, rejected_count=20, tolerance_status="STOP"))
        db.commit()
    finally:
        db.close()

    with TestClient(app) as client:
        admin_headers = _login(client, "admin@marketflow.local")
        ops_headers = _login(client, "ops@marketflow.local")
        submitted = client.post(
            f"/api/v1/runs/{run_id}/decision",
            headers=admin_headers,
            json={"decision": "APPROVE", "comment": "Request continuation after review."},
        )
        assert submitted.status_code == 201, submitted.text
        approval_id = submitted.json()["approval_id"]

        listed = client.get("/api/v1/runs/approvals", headers=ops_headers)
        assert listed.status_code == 200, listed.text
        request = next(item for item in listed.json() if item["id"] == approval_id)
        assert request["run_id"] == run_id
        assert request["raw_file_name"] == "admin-review.csv"
        assert request["status"] == "PENDING"

        own_decision = client.post(
            f"/api/v1/runs/approvals/{approval_id}/decide",
            headers=admin_headers,
            json={"decision": "APPROVE", "comment": "Attempted approval."},
        )
        assert own_decision.status_code == 403, own_decision.text

        db = SessionLocal()
        try:
            other_partner = db.query(Partner).filter(Partner.id != request["partner_id"]).first()
            ops_user = db.query(User).filter(User.email == "ops@marketflow.local").first()
            assert other_partner is not None and ops_user is not None
            ops_user.partner_accesses.clear()
            ops_user.partner_id = other_partner.id
            db.commit()
        finally:
            db.close()

        scoped = client.get("/api/v1/runs/approvals", headers=ops_headers)
        assert scoped.status_code == 200, scoped.text
        assert all(item["id"] != approval_id for item in scoped.json())

        scoped_decision = client.post(
            f"/api/v1/runs/approvals/{approval_id}/decide",
            headers=ops_headers,
            json={"decision": checker_decision, "comment": "Attempted approval outside partner scope."},
        )
        assert scoped_decision.status_code == 403, scoped_decision.text

        db = SessionLocal()
        try:
            ops_user = db.query(User).filter(User.email == "ops@marketflow.local").first()
            assert ops_user is not None
            ops_user.partner_id = request["partner_id"]
            db.commit()
        finally:
            db.close()

        decided = client.post(
            f"/api/v1/runs/approvals/{approval_id}/decide",
            headers=ops_headers,
            json={"decision": checker_decision, "comment": "Operations reviewed the request."},
        )
        assert decided.status_code == 200, decided.text
        assert decided.json()["status"] == ("APPROVED" if checker_decision == "APPROVE" else "REJECTED")
        assert decided.json()["run_status"] == expected_run_status

        refreshed = client.get("/api/v1/runs/approvals", headers=ops_headers)
        updated = next(item for item in refreshed.json() if item["id"] == approval_id)
        assert updated["status"] == decided.json()["status"]
        assert updated["checker_id"] == decided.json()["checker_id"]
        assert updated["comment"] == "Operations reviewed the request."
