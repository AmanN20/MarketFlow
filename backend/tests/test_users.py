import uuid

from fastapi.testclient import TestClient

from app.main import app


def _login(client: TestClient, email: str, password: str = "MarketFlow!2026") -> dict:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_non_admin_blocked_from_user_management() -> None:
    with TestClient(app) as client:
        for email in ("ops@marketflow.local", "analyst@marketflow.local", "viewer@marketflow.local"):
            token = _login(client, email)["access_token"]
            resp = client.get("/api/v1/users", headers={"Authorization": f"Bearer {token}"})
            assert resp.status_code == 403


def test_admin_create_multi_partner_user_isolation_and_deactivation() -> None:
    with TestClient(app) as client:
        admin_token = _login(client, "admin@marketflow.local")["access_token"]
        admin_headers = {"Authorization": f"Bearer {admin_token}"}

        # 1. Admin lists all users
        list_resp = client.get("/api/v1/users", headers=admin_headers)
        assert list_resp.status_code == 200
        assert len(list_resp.json()) >= 4

        # 2. Admin creates User A with access to Partner 1 and Partner 2
        unique_email = f"multi-{uuid.uuid4().hex[:8]}@marketflow.local"
        create_resp = client.post(
            "/api/v1/users",
            headers=admin_headers,
            json={
                "email": unique_email,
                "full_name": "Multi Partner Analyst",
                "password": "StrongPass!2026",
                "role": "ANALYST",
                "partner_ids": [1, 2],
            },
        )
        assert create_resp.status_code == 201, create_resp.text
        created = create_resp.json()
        assert created["partner_ids"] == [1, 2]
        user_id = created["id"]

        # 3. User A sees Partner 1 and 2, blocked from Partner 3 with HTTP 403
        user_token = _login(client, unique_email, "StrongPass!2026")["access_token"]
        user_headers = {"Authorization": f"Bearer {user_token}"}

        p_list = client.get("/api/v1/partners", headers=user_headers)
        assert p_list.status_code == 200
        assert {p["id"] for p in p_list.json()} == {1, 2}

        assert client.get("/api/v1/partners/1/layout", headers=user_headers).status_code == 200
        assert client.get("/api/v1/partners/2/layout", headers=user_headers).status_code == 200
        assert client.get("/api/v1/partners/3/layout", headers=user_headers).status_code == 403

        # 4. Admin updates User A to Partner 3 only
        upd_resp = client.put(
            f"/api/v1/users/{user_id}/partners",
            headers=admin_headers,
            json={"partner_ids": [3]},
        )
        assert upd_resp.status_code == 200
        assert upd_resp.json()["partner_ids"] == [3]
        assert client.get("/api/v1/partners/1/layout", headers=user_headers).status_code == 403
        assert client.get("/api/v1/partners/3/layout", headers=user_headers).status_code == 200

        # 5. Admin deactivates User A -> existing token & new login both blocked
        deact_resp = client.patch(
            f"/api/v1/users/{user_id}/status",
            headers=admin_headers,
            json={"is_active": False},
        )
        assert deact_resp.status_code == 200
        assert deact_resp.json()["is_active"] is False

        assert client.get("/api/v1/auth/me", headers=user_headers).status_code == 401
        login_blocked = client.post(
            "/api/v1/auth/login",
            json={"email": unique_email, "password": "StrongPass!2026"},
        )
        assert login_blocked.status_code == 403
