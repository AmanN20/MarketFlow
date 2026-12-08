from fastapi.testclient import TestClient

from app.main import app


def test_api_info() -> None:
    client = TestClient(app)
    resp = client.get("/api/v1/info")
    assert resp.status_code == 200
    assert resp.json()["app"] == "MarketFlow"
