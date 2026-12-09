import uuid

from fastapi.testclient import TestClient

from app.main import app
from app.services.storage import storage_client


def _login(client: TestClient, email: str) -> dict:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": "MarketFlow!2026"})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_data_ops_upload_archives_raw_file_and_creates_run() -> None:
    with TestClient(app) as client:
        headers = _login(client, "ops@marketflow.local")
        partners = client.get("/api/v1/partners", headers=headers)
        assert partners.status_code == 200
        partner = partners.json()[0]
        campaign = partner["campaigns"][0]
        content = b"first_name,last_name,address_1,city,state,zip\nAva,Stone,1 Main St,Chicago,IL,60601\n"
        filename = f"upload-test-{uuid.uuid4().hex}.csv"

        response = client.post(
            "/api/v1/runs/upload",
            headers=headers,
            data={"partner_id": str(partner["id"]), "campaign_id": str(campaign["id"]), "received_date": "2026-12-09"},
            files={"file": (filename, content, "text/csv")},
        )

        assert response.status_code == 201, response.text
        run = response.json()
        assert run["status"] == "QUEUED"
        assert run["raw_file_name"] == filename
        assert run["raw_checksum_sha256"] == storage_client.sha256_bytes(content)
        assert storage_client.get_bytes(run["raw_file_uri"]) == content


def test_analyst_cannot_upload_partner_file() -> None:
    with TestClient(app) as client:
        headers = _login(client, "analyst@marketflow.local")
        response = client.post(
            "/api/v1/runs/upload",
            headers=headers,
            data={"partner_id": "1", "campaign_id": "1", "received_date": "2026-12-09"},
            files={"file": ("blocked.csv", b"a,b\n1,2\n", "text/csv")},
        )
        assert response.status_code == 403
