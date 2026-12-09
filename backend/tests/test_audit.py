import uuid

from fastapi.testclient import TestClient

from app.main import app
from app.services.audit import sanitize_audit_value


def _login(client: TestClient, email: str, password: str = "MarketFlow!2026") -> dict:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def test_audit_snapshot_redacts_pii_and_secrets() -> None:
    snapshot = sanitize_audit_value(
        {
            "role": "ANALYST",
            "full_name": "Person Name",
            "email": "person@example.com",
            "password": "never-store-this",
            "partner_ids": [1, 2],
        }
    )
    assert snapshot["role"] == "ANALYST"
    assert snapshot["partner_ids"] == [1, 2]
    assert snapshot["full_name"] == "[REDACTED]"
    assert snapshot["password"] == "[REDACTED]"


def test_admin_audit_log_can_filter_and_non_authorized_roles_are_blocked() -> None:
    with TestClient(app) as client:
        admin = _login(client, "admin@marketflow.local")
        headers = {"Authorization": f"Bearer {admin['access_token']}"}
        email = f"audit-{uuid.uuid4().hex[:8]}@marketflow.local"

        created = client.post(
            "/api/v1/users",
            headers=headers,
            json={
                "email": email,
                "full_name": "Audit Test User",
                "password": "StrongPass!2026",
                "role": "ANALYST",
                "partner_ids": [1],
            },
        )
        assert created.status_code == 201, created.text
        user_id = created.json()["id"]

        filtered = client.get(
            "/api/v1/audit-logs",
            headers=headers,
            params={"action": "USER_CREATED", "user_id": admin["user"]["id"]},
        )
        assert filtered.status_code == 200, filtered.text
        assert any(item["entity_id"] == str(user_id) for item in filtered.json())
        record = next(item for item in filtered.json() if item["entity_id"] == str(user_id))
        assert "email" not in (record["new_value"] or {})

        analyst = _login(client, "analyst@marketflow.local")
        denied = client.get(
            "/api/v1/audit-logs",
            headers={"Authorization": f"Bearer {analyst['access_token']}"},
        )
        assert denied.status_code == 403
