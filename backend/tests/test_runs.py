import uuid

from fastapi.testclient import TestClient

from app.main import app
from app.services.storage import storage_client
from app.services.rulesets import published_ruleset_for
from app.db.session import SessionLocal


def _login(client: TestClient, email: str) -> dict:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": "MarketFlow!2026"})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _partner_with_complete_layout(client: TestClient, headers: dict) -> tuple[dict, dict]:
    partners = client.get("/api/v1/partners", headers=headers).json()
    required = {"first_name", "last_name", "address_1", "city", "state", "zip"}
    for partner in partners:
        mapping = (partner.get("layout") or {}).get("column_map", {})
        if required.issubset(set(mapping.values())) and partner["campaigns"]:
            return partner, mapping
    raise AssertionError("No seeded partner has a complete active layout")


def test_data_ops_upload_archives_raw_file_and_creates_run() -> None:
    with TestClient(app) as client:
        headers = _login(client, "ops@marketflow.local")
        partner, mapping = _partner_with_complete_layout(client, headers)
        campaign = partner["campaigns"][0]
        columns = list(mapping.keys())
        values = {"first_name": "Ava", "last_name": "Stone", "address_1": "1 Main St", "city": "Chicago", "state": "IL", "zip": "60601"}
        content = (",".join(columns) + "\n" + ",".join(values.get(mapping[column], "") for column in columns) + "\n").encode()
        filename = f"upload-test-{uuid.uuid4().hex}.csv"

        response = client.post(
            "/api/v1/runs/upload",
            headers=headers,
            data={"partner_id": str(partner["id"]), "campaign_id": str(campaign["id"]), "received_date": "2026-12-09"},
            files={"file": (filename, content, "text/csv")},
        )

        assert response.status_code == 202, response.text
        run = response.json()
        assert run["status"] == "QUEUED"
        assert run["raw_file_name"] == filename
        assert run["raw_checksum_sha256"] == storage_client.sha256_bytes(content)
        assert storage_client.get_bytes(run["raw_file_uri"]) == content
        db = SessionLocal()
        try:
            assert run["ruleset_version_id"] == published_ruleset_for(db).id
        finally:
            db.close()


def test_run_history_returns_filterable_summary_without_record_data() -> None:
    with TestClient(app) as client:
        headers = _login(client, "ops@marketflow.local")
        partner, mapping = _partner_with_complete_layout(client, headers)
        campaign = partner["campaigns"][0]
        columns = list(mapping.keys())
        values = {"first_name": "History", "last_name": "Example", "address_1": "1 Main St", "city": "Chicago", "state": "IL", "zip": "60601"}
        content = (",".join(columns) + "\n" + ",".join(values.get(mapping[column], "") for column in columns) + "\n").encode()
        response = client.post(
            "/api/v1/runs/upload",
            headers=headers,
            data={"partner_id": str(partner["id"]), "campaign_id": str(campaign["id"]), "received_date": "2026-12-09"},
            files={"file": (f"history-{uuid.uuid4().hex}.csv", content, "text/csv")},
        )
        assert response.status_code == 202, response.text
        run_id = response.json()["run_id"]

        history = client.get(
            "/api/v1/runs?status=QUEUED&date_from=2026-12-09&date_to=2026-12-09",
            headers=headers,
        )
        assert history.status_code == 200, history.text
        summary = next(item for item in history.json() if item["run_id"] == run_id)
        assert summary["partner_name"] == partner["name"]
        assert summary["campaign_name"] == campaign["name"]
        assert summary["counts"] == {"input": 0, "mail": 0, "rejected": 0, "pending": 0}
        assert summary["tolerance_breaches"] == []
        assert "first_name" not in summary


def test_empty_file_is_archived_as_rejected_intake() -> None:
    with TestClient(app) as client:
        headers = _login(client, "ops@marketflow.local")
        response = client.post(
            "/api/v1/runs/upload",
            headers=headers,
            data={"partner_id": "1", "campaign_id": "1", "received_date": "2026-12-09"},
            files={"file": ("empty.csv", b"", "text/csv")},
        )
        assert response.status_code == 202, response.text
        assert response.json()["status"] == "REJECTED_INTAKE"
        assert response.json()["intake_rejection_reason"] == "Uploaded file is empty"


def test_missing_mapped_column_is_rejected_with_exact_reason() -> None:
    with TestClient(app) as client:
        headers = _login(client, "ops@marketflow.local")
        partner, mapping = _partner_with_complete_layout(client, headers)
        zip_source = next(source for source, standard in mapping.items() if standard == "zip")
        columns = [column for column in mapping if column != zip_source]
        content = (",".join(columns) + "\n" + ",".join("value" for _ in columns) + "\n").encode()
        response = client.post(
            "/api/v1/runs/upload",
            headers=headers,
            data={"partner_id": str(partner["id"]), "campaign_id": str(partner["campaigns"][0]["id"]), "received_date": "2026-12-09"},
            files={"file": ("missing-column.csv", content, "text/csv")},
        )
        assert response.status_code == 202, response.text
        assert response.json()["status"] == "REJECTED_INTAKE"
        assert response.json()["intake_rejection_reason"] == f"Missing mandatory column: {zip_source}"


def test_corrupt_xlsx_is_rejected_as_unreadable() -> None:
    with TestClient(app) as client:
        headers = _login(client, "ops@marketflow.local")
        response = client.post(
            "/api/v1/runs/upload",
            headers=headers,
            data={"partner_id": "1", "campaign_id": "1", "received_date": "2026-12-09"},
            files={"file": ("corrupt.xlsx", b"not-an-xlsx-workbook", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert response.status_code == 202, response.text
        assert response.json()["status"] == "REJECTED_INTAKE"
        assert response.json()["intake_rejection_reason"] == "File is corrupt or unreadable"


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
