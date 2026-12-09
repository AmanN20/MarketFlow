from fastapi.testclient import TestClient

from app.main import app
from app.db.session import SessionLocal
from app.services.suppression import find_suppression_reasons


def _login(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@marketflow.local", "password": "MarketFlow!2026"},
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
