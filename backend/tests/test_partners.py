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
