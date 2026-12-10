from fastapi.testclient import TestClient

from app.main import app
from app.db.models import ReferenceVersion
from app.db.session import SessionLocal
from app.services.suppression import find_suppression_reasons


def _login(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@marketflow.local", "password": "MarketFlow!2026"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _login_as(client: TestClient, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "MarketFlow!2026"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_reference_upload_validation_and_publish() -> None:
    with TestClient(app) as client:
        login = _login(client)
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        response = client.post(
            "/api/v1/reference-data/CASS/upload",
            headers=headers,
            files={
                "file": (
                    "cass-test.csv",
                    b"address_std,city_std,state,zip5,zip4,dpv_status\n123 MAIN ST,CHICAGO,IL,60601,1234,CONFIRMED\n",
                    "text/csv",
                )
            },
        )
        assert response.status_code == 201, response.text
        item = response.json()
        assert item["status"] == "VALIDATED"
        assert item["record_count"] == 1

        published = client.post(f"/api/v1/reference-data/{item['id']}/publish", headers=headers)
        assert published.status_code == 200, published.text
        assert published.json()["status"] == "PUBLISHED"


def test_ruleset_draft_publish_preserves_previous_version() -> None:
    with TestClient(app) as client:
        login = _login(client)
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        response = client.post(
            "/api/v1/rulesets",
            headers=headers,
            json={
                "validation_rules": {"min_age": 21},
                "hygiene_rules": {"street_abbreviations": {"STREET": "ST"}},
                "match_key_config": {"fields": ["last_name", "zip5"]},
                "scoring_config": {"base_score": 40},
            },
        )
        assert response.status_code == 201, response.text
        draft = response.json()
        assert draft["status"] == "DRAFT"

        published = client.post(f"/api/v1/rulesets/{draft['id']}/publish", headers=headers)
        assert published.status_code == 200, published.text
        assert published.json()["status"] == "PUBLISHED"

        history = client.get("/api/v1/rulesets", headers=headers)
        assert history.status_code == 200
        current = next(item for item in history.json() if item["id"] == draft["id"])
        assert current["status"] == "PUBLISHED"
        assert current["validation_rules"]["min_age"] == 21


def test_ruleset_draft_accepts_json_object_text_from_older_form() -> None:
    with TestClient(app) as client:
        login = _login(client)
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        response = client.post(
            "/api/v1/rulesets",
            headers=headers,
            json={
                "validation_rules": {"required_fields": ["first_name"]},
                "hygiene_rules": "{}",
                "match_key_config": {"fields": ["last_name", "zip5"]},
                "scoring_config": {"base_score": 0},
            },
        )
        assert response.status_code == 201, response.text
        assert response.json()["hygiene_rules"] == {}


def test_future_published_ruleset_does_not_retire_current_ruleset() -> None:
    from datetime import datetime, timedelta, timezone
    from app.db.session import SessionLocal
    from app.services.rulesets import published_ruleset_for

    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {_login(client)['access_token']}"}
        db = SessionLocal()
        try:
            current = published_ruleset_for(db)
            assert current is not None
            current_id = current.id
        finally:
            db.close()

        starts = datetime.now(timezone.utc) + timedelta(days=2)
        draft = client.post(
            "/api/v1/rulesets",
            headers=headers,
            json={"validation_rules": {}, "hygiene_rules": {}, "match_key_config": {"fields": ["last_name", "zip5"]}, "scoring_config": {}, "effective_from": starts.isoformat()},
        )
        assert draft.status_code == 201, draft.text
        published = client.post(f"/api/v1/rulesets/{draft.json()['id']}/publish", headers=headers)
        assert published.status_code == 200, published.text

        db = SessionLocal()
        try:
            assert published_ruleset_for(db).id == current_id
            assert published_ruleset_for(db, starts + timedelta(seconds=1)).id == draft.json()["id"]
        finally:
            db.close()


def test_data_ops_ruleset_publish_requires_admin_checker() -> None:
    with TestClient(app) as client:
        ops = _login_as(client, "ops@marketflow.local")
        ops_headers = {"Authorization": f"Bearer {ops['access_token']}"}
        created = client.post(
            "/api/v1/rulesets",
            headers=ops_headers,
            json={
                "validation_rules": {"min_age": 25},
                "hygiene_rules": {},
                "match_key_config": {"fields": ["last_name", "zip5"]},
                "scoring_config": {"base_score": 45},
            },
        )
        assert created.status_code == 201, created.text
        ruleset = created.json()

        submitted = client.post(f"/api/v1/rulesets/{ruleset['id']}/publish", headers=ops_headers)
        assert submitted.status_code == 202, submitted.text
        request_id = submitted.json()["approval_request_id"]

        admin = _login(client)
        admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}
        requests = client.get("/api/v1/ruleset-requests", headers=admin_headers)
        assert requests.status_code == 200, requests.text
        assert any(item["id"] == request_id and item["status"] == "PENDING" for item in requests.json())

        decided = client.post(
            f"/api/v1/ruleset-requests/{request_id}/decide",
            headers=admin_headers,
            json={"decision": "APPROVE", "comment": "Reviewed the proposed validation change."},
        )
        assert decided.status_code == 200, decided.text
        assert decided.json()["status"] == "APPROVED"
        assert decided.json()["ruleset"]["status"] == "PUBLISHED"


def test_named_exclusion_dataset_is_persisted_and_used_by_suppression_lookup() -> None:
    with TestClient(app) as client:
        login = _login(client)
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        response = client.post(
            "/api/v1/reference-data/DECEASED/upload",
            headers=headers,
            files={
                "file": (
                    "deceased-test.csv",
                    b"first_name,last_name,address_std,zip5,date_of_death\nJane,Doe,123 MAIN ST,60601,2024-01-01\n",
                    "text/csv",
                )
            },
        )
        assert response.status_code == 201, response.text
        item = response.json()
        assert item["status"] == "VALIDATED"
        published = client.post(f"/api/v1/reference-data/{item['id']}/publish", headers=headers)
        assert published.status_code == 200, published.text

        db = SessionLocal()
        try:
            reasons = find_suppression_reasons(
                db,
                {"first_name": "Jane", "last_name": "Doe", "address_std": "123 MAIN ST", "zip5": "60601"},
            )
        finally:
            db.close()
        assert "SUPP_DECEASED" in reasons


def test_data_ops_suppression_upload_requires_admin_approval() -> None:
    with TestClient(app) as client:
        ops_login = _login_as(client, "ops@marketflow.local")
        ops_headers = {"Authorization": f"Bearer {ops_login['access_token']}"}
        response = client.post(
            "/api/v1/reference-data/DO_NOT_MAIL/upload",
            headers=ops_headers,
            files={
                "file": (
                    "do-not-mail-workflow.csv",
                    b"first_name,last_name,address_std,zip5\nWorkflow,Test,1 MAIN ST,60609\n",
                    "text/csv",
                )
            },
        )
        assert response.status_code == 201, response.text
        item = response.json()
        assert item["approval_status"] == "PENDING"
        assert item["status"] == "VALIDATED"
        assert item["approval_request_id"]

        admin_login = _login(client)
        admin_headers = {"Authorization": f"Bearer {admin_login['access_token']}"}
        requests = client.get("/api/v1/suppression-requests", headers=admin_headers)
        assert requests.status_code == 200, requests.text
        request = next(item for item in requests.json() if item["id"] == response.json()["approval_request_id"])
        decided = client.post(
            f"/api/v1/suppression-requests/{request['id']}/decide",
            headers=admin_headers,
            json={"decision": "APPROVE", "comment": "Validated synthetic suppression file."},
        )
        assert decided.status_code == 200, decided.text
        assert decided.json()["status"] == "APPROVED"

        db = SessionLocal()
        try:
            active = db.query(ReferenceVersion).filter_by(id=item["id"]).first()
            assert active.status == "PUBLISHED"
            assert active.is_active is True
        finally:
            db.close()


def test_admin_can_configure_product_state_and_cooldown_rule() -> None:
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {_login(client)['access_token']}"}
        response = client.post(
            "/api/v1/suppression-rules",
            headers=headers,
            json={"product_code": "CONFIG_TEST_PRODUCT", "excluded_states": ["NY", "CA"], "contact_frequency_days": 45},
        )
        assert response.status_code == 201, response.text
        rule = response.json()
        assert rule["excluded_states"] == ["NY", "CA"]
        assert rule["contact_frequency_days"] == 45

        listed = client.get("/api/v1/suppression-rules", headers=headers)
        assert listed.status_code == 200
        assert any(item["id"] == rule["id"] for item in listed.json())

        updated = client.put(
            f"/api/v1/suppression-rules/{rule['id']}",
            headers=headers,
            json={"product_code": "CONFIG_TEST_PRODUCT", "excluded_states": ["TX"], "contact_frequency_days": 60},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["excluded_states"] == ["TX"]
        assert updated.json()["contact_frequency_days"] == 60
