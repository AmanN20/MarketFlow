import uuid

from fastapi.testclient import TestClient

from app.main import app


def _login(client: TestClient, email: str, password: str = "MarketFlow!2026") -> dict:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def test_admin_can_onboard_edit_and_configure_partner() -> None:
    with TestClient(app) as client:
        login = _login(client, "admin@marketflow.local")
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        code = f"TEST_PARTNER_{uuid.uuid4().hex[:8].upper()}"

        created = client.post(
            "/api/v1/partners",
            headers=headers,
            json={
                "code": code,
                "name": "Test Partner",
                "contacts_json": {
                    "contact_person": "Operations Contact",
                    "email": "ops@example.com",
                    "phone": "555-0100",
                },
                "delivery_schedule_cron": "0 7 * * 2",
            },
        )
        assert created.status_code == 201, created.text
        partner_id = created.json()["id"]

        duplicate = client.post(
            "/api/v1/partners",
            headers=headers,
            json={"code": code, "name": "Duplicate Partner"},
        )
        assert duplicate.status_code == 400

        updated = client.put(
            f"/api/v1/partners/{partner_id}",
            headers=headers,
            json={"name": "Updated Test Partner", "is_active": False},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["is_active"] is False

        tolerances = client.put(
            f"/api/v1/partners/{partner_id}/tolerances",
            headers=headers,
            json={
                "rules": [
                    {
                        "step_name": "VALIDATION",
                        "metric_name": "REJECT_RATE",
                        "warn_threshold_pct": 3,
                        "stop_threshold_pct": 7,
                    }
                ]
            },
        )
        assert tolerances.status_code == 200, tolerances.text
        validation = next(item for item in tolerances.json() if item["step_name"] == "VALIDATION" and item["is_effective"])
        assert validation["is_partner_override"] is True
        assert validation["stop_threshold_pct"] == 7

        detail = client.get(f"/api/v1/partners/{partner_id}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["contacts"]["contact_person"] == "Operations Contact"

        listed = client.get("/api/v1/partners", headers=headers)
        assert listed.status_code == 200
        listed_partner = next(item for item in listed.json() if item["id"] == partner_id)
        assert listed_partner["is_active"] is False


def test_non_admin_cannot_manage_partners() -> None:
    with TestClient(app) as client:
        login = _login(client, "ops@marketflow.local")
        response = client.post(
            "/api/v1/partners",
            headers={"Authorization": f"Bearer {login['access_token']}"},
            json={"code": "NOT_ALLOWED", "name": "Not Allowed"},
        )
        assert response.status_code == 403


def test_data_ops_layout_submission_requires_admin_approval() -> None:
    with TestClient(app) as client:
        ops_headers = {"Authorization": f"Bearer {_login(client, 'ops@marketflow.local')['access_token']}"}
        mapping = {
            "FNAME_NEW": "first_name",
            "LNAME_NEW": "last_name",
            "ADDR_NEW": "address_1",
            "CITY_NEW": "city",
            "STATE_NEW": "state",
            "ZIP_NEW": "zip",
        }
        submitted = client.put(
            "/api/v1/partners/1/layout",
            headers=ops_headers,
            json={
                "file_format": "CSV",
                "column_map_json": mapping,
            },
        )
        assert submitted.status_code == 200, submitted.text
        request = submitted.json()
        assert request["status"] == "PENDING"

        active = client.get("/api/v1/partners/1/layout", headers=ops_headers)
        assert active.status_code == 200
        initial_version = active.json()["version"]

        admin_headers = {"Authorization": f"Bearer {_login(client, 'admin@marketflow.local')['access_token']}"}
        requests = client.get("/api/v1/partners/layout-requests", headers=admin_headers)
        assert requests.status_code == 200
        assert any(item["id"] == request["request_id"] and item["status"] == "PENDING" for item in requests.json())

        decided = client.post(
            f"/api/v1/partners/layout-requests/{request['request_id']}/decide",
            headers=admin_headers,
            json={"decision": "APPROVE", "comment": "Mapping reviewed and approved."},
        )
        assert decided.status_code == 200, decided.text
        assert decided.json()["status"] == "APPROVED"

        active_after_approval = client.get("/api/v1/partners/1/layout", headers=admin_headers)
        assert active_after_approval.status_code == 200
        assert active_after_approval.json()["version"] == initial_version + 1
        assert active_after_approval.json()["column_map"] == mapping
