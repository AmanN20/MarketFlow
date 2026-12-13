from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import uuid

from app.api.v1.auth import RegisterRequest, register
from app.db.models import User
from app.db.session import Base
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


def test_public_signup_only_allows_campaign_creator_after_initial_setup() -> None:
    with TestClient(app) as client:
        for role in ("DATA_OPS", "ANALYST", "READ_ONLY"):
            response = client.post("/api/v1/auth/register", json={"email": f"{role.lower()}-{uuid.uuid4().hex}@example.com", "full_name": "Test User", "password": "StrongPass!2026", "role": role})
            assert response.status_code == 403

        admin_response = client.post("/api/v1/auth/register", json={"email": f"admin-{uuid.uuid4().hex}@example.com", "full_name": "New Admin", "password": "StrongPass!2026", "role": "ADMIN"})
        assert admin_response.status_code == 403

        campaign_response = client.post("/api/v1/auth/register", json={"email": f"campaign-{uuid.uuid4().hex}@example.com", "full_name": "Campaign Creator", "password": "StrongPass!2026", "role": "CAMPAIGN_CREATOR"})
        assert campaign_response.status_code == 201
        assert campaign_response.json()["user"]["role"] == "CAMPAIGN_CREATOR"


def test_first_admin_can_register_in_empty_installation() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        result = register(RegisterRequest(email="first-admin@example.com", full_name="First Admin", password="StrongPass!2026", role="ADMIN"), db)
        assert result.user.role == "ADMIN"
        assert db.query(User).filter(User.role == "ADMIN").count() == 1
    engine.dispose()


def test_campaign_creator_owns_campaign_writes():
    with TestClient(app) as client:
        login = client.post("/api/v1/auth/login", json={"email": "admin@marketflow.local", "password": "MarketFlow!2026"})
        admin = {"Authorization": "Bearer " + login.json()["access_token"]}
        account = client.post("/api/v1/auth/register", json={"email": f"creator-{uuid.uuid4().hex}@example.com",
                              "full_name": "Test Creator", "role": "CAMPAIGN_CREATOR", "password": "StrongPass!2026"})
        creator = {"Authorization": "Bearer " + account.json()["access_token"]}
        partner = client.get("/api/v1/partners", headers=admin).json()[0]
        data = {"name": "Role check", "partner_id": partner["id"], "product_code": "TEST",
                "max_mail_quantity": 10, "control_group_pct": 0, "drop_date": "2027-01-01"}
        url = "/api/v1/campaigns"
        assert client.post(url, headers=admin, json=data).status_code == 403
        created = client.post(url, headers=creator, json=data)
        assert created.status_code == 201, created.text
        item = f"{url}/{created.json()['id']}"
        assert client.put(item, headers=admin, json={"name": "Changed"}).status_code == 403
        assert client.put(item, headers=creator, json={"name": "Changed"}).status_code == 200
        assert any(c["id"] == created.json()["id"] for c in client.get(url, headers=admin).json())
