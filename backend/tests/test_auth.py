from fastapi.testclient import TestClient

from app.main import app


def test_login_role_portal_enforcement() -> None:
    with TestClient(app) as client:
        # Data Ops seeded user succeeds on DATA_OPS portal
        ok_resp = client.post(
            "/api/v1/auth/login",
            json={
                "email": "ops@marketflow.local",
                "password": "MarketFlow!2026",
                "expected_role": "DATA_OPS",
            },
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["user"]["role"] == "DATA_OPS"

        # Data Ops user blocked from ADMIN portal
        bad_resp = client.post(
            "/api/v1/auth/login",
            json={
                "email": "ops@marketflow.local",
                "password": "MarketFlow!2026",
                "expected_role": "ADMIN",
            },
        )
        assert bad_resp.status_code == 403
