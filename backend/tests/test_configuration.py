from fastapi.testclient import TestClient

from app.main import app
from app.db.models import Policyholder, ReferenceVersion, User
from app.db.session import SessionLocal
from app.core.security import hash_password
from app.services.suppression import find_suppression_reasons
from app.services.reference_scope import pinned_reference_versions


def _login(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@marketflow.local", "password": "MarketFlow!2026"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _login_as(client: TestClient, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "MarketFlow!2026"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_reference_upload_validation_and_publish() -> None:
    from app.db.models import ReferenceVersion

    with SessionLocal() as db:
        previous_cass = [
            (item.id, item.status, item.is_active)
            for item in db.query(ReferenceVersion).filter_by(ref_type="CASS").all()
        ]
    uploaded_reference_id = None
    with TestClient(app) as client:
        try:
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
            uploaded_reference_id = item["id"]
            assert item["status"] == "VALIDATED"
            assert item["record_count"] == 1

            published = client.post(f"/api/v1/reference-data/{item['id']}/publish", headers=headers)
            assert published.status_code == 200, published.text
            assert published.json()["status"] == "PUBLISHED"
        finally:
            with SessionLocal() as db:
                if uploaded_reference_id is not None:
                    uploaded = db.get(ReferenceVersion, uploaded_reference_id)
                    if uploaded:
                        uploaded.status = "RETIRED"
                        uploaded.is_active = False
                for reference_id, status, is_active in previous_cass:
                    previous = db.get(ReferenceVersion, reference_id)
                    if previous:
                        previous.status = status
                        previous.is_active = is_active
                db.commit()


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


def test_ruleset_draft_accepts_json_object_text_from_older_form() -> None:
    with TestClient(app) as client:
        login = _login(client)
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        response = client.post(
            "/api/v1/rulesets",
            headers=headers,
            json={
                "validation_rules": {"required_fields": ["first_name"]},
                "hygiene_rules": "{}",
                "match_key_config": {"fields": ["last_name", "zip5"]},
                "scoring_config": {"base_score": 0},
            },
        )
        assert response.status_code == 201, response.text
        assert response.json()["hygiene_rules"] == {}


def test_new_published_ruleset_applies_immediately_despite_legacy_effective_date() -> None:
    from datetime import datetime, timedelta, timezone
    from app.db.session import SessionLocal
    from app.services.rulesets import published_ruleset_for

    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {_login(client)['access_token']}"}
        db = SessionLocal()
        try:
            current = published_ruleset_for(db)
            assert current is not None
            current_id = current.id
        finally:
            db.close()

        starts = datetime.now(timezone.utc) + timedelta(days=2)
        draft = client.post(
            "/api/v1/rulesets",
            headers=headers,
            json={"validation_rules": {}, "hygiene_rules": {}, "match_key_config": {"fields": ["last_name", "zip5"]}, "scoring_config": {}, "effective_from": starts.isoformat()},
        )
        assert draft.status_code == 201, draft.text
        published = client.post(f"/api/v1/rulesets/{draft.json()['id']}/publish", headers=headers)
        assert published.status_code == 200, published.text
        assert current_id != draft.json()["id"]

        db = SessionLocal()
        try:
            assert published_ruleset_for(db).id == draft.json()["id"]
            assert published_ruleset_for(db, starts + timedelta(seconds=1)).id == draft.json()["id"]
        finally:
            db.close()


def test_data_ops_ruleset_publish_requires_admin_checker() -> None:
    with TestClient(app) as client:
        ops = _login_as(client, "ops@marketflow.local")
        ops_headers = {"Authorization": f"Bearer {ops['access_token']}"}
        created = client.post(
            "/api/v1/rulesets",
            headers=ops_headers,
            json={
                "partner_id": 1,
                "validation_rules": {"min_age": 25},
                "hygiene_rules": {},
                "match_key_config": {"fields": ["last_name", "zip5"]},
                "scoring_config": {"base_score": 45},
            },
        )
        assert created.status_code == 201, created.text
        ruleset = created.json()

        submitted = client.post(f"/api/v1/rulesets/{ruleset['id']}/publish", headers=ops_headers)
        assert submitted.status_code == 202, submitted.text
        request_id = submitted.json()["approval_request_id"]

        admin = _login(client)
        admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}
        requests = client.get("/api/v1/ruleset-requests", headers=admin_headers)
        assert requests.status_code == 200, requests.text
        assert any(item["id"] == request_id and item["status"] == "PENDING" for item in requests.json())

        decided = client.post(
            f"/api/v1/ruleset-requests/{request_id}/decide",
            headers=admin_headers,
            json={"decision": "APPROVE", "comment": "Reviewed the proposed validation change."},
        )
        assert decided.status_code == 200, decided.text
        assert decided.json()["status"] == "APPROVED"
        assert decided.json()["ruleset"]["status"] == "PUBLISHED"


def test_submitted_ruleset_cannot_change_during_admin_review() -> None:
    payload = {
        "partner_id": 1,
        "validation_rules": {"required_fields": ["first_name"]},
        "hygiene_rules": {},
        "match_key_config": {"fields": ["last_name", "zip5"]},
        "scoring_config": {},
    }
    with TestClient(app) as client:
        ops = _login_as(client, "ops@marketflow.local")
        ops_headers = {"Authorization": f"Bearer {ops['access_token']}"}
        admin_headers = {"Authorization": f"Bearer {_login(client)['access_token']}"}
        created = client.post("/api/v1/rulesets", headers=ops_headers, json=payload)
        assert created.status_code == 201, created.text
        ruleset_id = created.json()["id"]

        other_maker_edit = client.put(f"/api/v1/rulesets/{ruleset_id}", headers=admin_headers, json=payload)
        assert other_maker_edit.status_code == 403
        submitted = client.post(f"/api/v1/rulesets/{ruleset_id}/publish", headers=ops_headers)
        assert submitted.status_code == 202, submitted.text
        pending_edit = client.put(f"/api/v1/rulesets/{ruleset_id}", headers=ops_headers, json={**payload, "validation_rules": {"required_fields": ["zip"]}})
        assert pending_edit.status_code == 409
        other_maker_publish = client.post(f"/api/v1/rulesets/{ruleset_id}/publish", headers=admin_headers)
        assert other_maker_publish.status_code == 403
        own_requests = client.get("/api/v1/ruleset-requests", headers=ops_headers)
        assert own_requests.status_code == 200
        assert any(item["id"] == submitted.json()["approval_request_id"] for item in own_requests.json())

        decided = client.post(
            f"/api/v1/ruleset-requests/{submitted.json()['approval_request_id']}/decide",
            headers=admin_headers,
            json={"decision": "REJECT", "comment": "Please adjust the required fields."},
        )
        assert decided.status_code == 200, decided.text
        revised = client.put(f"/api/v1/rulesets/{ruleset_id}", headers=ops_headers, json=payload)
        assert revised.status_code == 200, revised.text


def test_named_exclusion_dataset_is_persisted_and_used_by_suppression_lookup() -> None:
    with TestClient(app) as client:
        login = _login_as(client, "ops@marketflow.local")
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
        assert item["approval_status"] == "PENDING"
        admin_headers = {"Authorization": f"Bearer {_login(client)['access_token']}"}
        approved = client.post(
            f"/api/v1/suppression-requests/{item['approval_request_id']}/decide",
            headers=admin_headers,
            json={"decision": "APPROVE", "comment": "Validated test source."},
        )
        assert approved.status_code == 200, approved.text

        db = SessionLocal()
        try:
            reasons = find_suppression_reasons(
                db,
                {"first_name": "Jane", "last_name": "Doe", "address_std": "123 MAIN ST", "zip5": "60601"},
            )
        finally:
            db.close()
        assert "SUPP_DECEASED" in reasons


def test_data_ops_suppression_upload_requires_admin_approval() -> None:
    with TestClient(app) as client:
        ops_login = _login_as(client, "ops@marketflow.local")
        ops_headers = {"Authorization": f"Bearer {ops_login['access_token']}"}
        response = client.post(
            "/api/v1/reference-data/DO_NOT_MAIL/upload",
            headers=ops_headers,
            files={
                "file": (
                    "do-not-mail-workflow.csv",
                    b"first_name,last_name,address_std,zip5\nWorkflow,Test,1 MAIN ST,60609\n",
                    "text/csv",
                )
            },
        )
        assert response.status_code == 201, response.text
        item = response.json()
        assert item["approval_status"] == "PENDING"
        assert item["status"] == "VALIDATED"
        assert item["approval_request_id"]

        admin_login = _login(client)
        admin_headers = {"Authorization": f"Bearer {admin_login['access_token']}"}
        requests = client.get("/api/v1/suppression-requests", headers=admin_headers)
        assert requests.status_code == 200, requests.text
        request = next(item for item in requests.json() if item["id"] == response.json()["approval_request_id"])
        assert request["maker_role"] == "DATA_OPS"
        assert client.post(
            f"/api/v1/suppression-requests/{request['id']}/decide",
            headers=ops_headers,
            json={"decision": "APPROVE", "comment": "Self approval must fail."},
        ).status_code == 403
        decided = client.post(
            f"/api/v1/suppression-requests/{request['id']}/decide",
            headers=admin_headers,
            json={"decision": "APPROVE", "comment": "Validated synthetic suppression file."},
        )
        assert decided.status_code == 200, decided.text
        assert decided.json()["status"] == "APPROVED"

        db = SessionLocal()
        try:
            active = db.query(ReferenceVersion).filter_by(id=item["id"]).first()
            assert active.status == "PUBLISHED"
            assert active.is_active is True
        finally:
            db.close()


def test_database_source_creates_named_list_for_approval_and_run_selection() -> None:
    with TestClient(app) as client:
        ops_headers = {"Authorization": f"Bearer {_login_as(client, 'ops@marketflow.local')['access_token']}"}
        admin_headers = {"Authorization": f"Bearer {_login(client)['access_token']}"}
        partners = client.get("/api/v1/partners", headers=admin_headers).json()
        product = next(campaign["product_code"] for partner in partners for campaign in partner["campaigns"])
        owner = next(partner for partner in partners if any(campaign["product_code"] == product for campaign in partner["campaigns"]))
        sources = client.get("/api/v1/reference-data", headers=admin_headers).json()
        source = next(item for item in sources if item["ref_type"] == "POLICYHOLDERS" and item["status"] == "PUBLISHED" and item["product_code"] is None)
        response = client.post(
            "/api/v1/suppression-lists/from-database",
            headers=ops_headers,
            json={"source_reference_version_id": source["id"], "dataset_name": "Axis database exclusions",
                  "partner_id": owner["id"], "product_code": product},
        )
        assert response.status_code == 201, response.text
        item = response.json()
        assert item["status"] == "VALIDATED" and item["approval_status"] == "PENDING"
        assert item["dataset_name"] == "AXIS DATABASE EXCLUSIONS"
        assert item["storage_uri"] == f"database://suppression-source/{source['id']}"
        assert item["record_count"] == source["record_count"]
        assert client.post(f"/api/v1/reference-data/{item['id']}/publish", headers=admin_headers).status_code == 409

        db = SessionLocal()
        try:
            source_keys = {row.match_key for row in db.query(Policyholder).filter_by(reference_version_id=source["id"]).all()}
            copied = db.query(Policyholder).filter_by(reference_version_id=item["id"]).all()
            assert {row.match_key for row in copied} == source_keys
            assert all(not row.is_active for row in copied)
            assert item["id"] not in pinned_reference_versions(db, product).values()
        finally:
            db.close()

        approved = client.post(
            f"/api/v1/suppression-requests/{item['approval_request_id']}/decide",
            headers=admin_headers,
            json={"decision": "APPROVE", "comment": "Verified database source and product scope."},
        )
        assert approved.status_code == 200, approved.text
        db = SessionLocal()
        try:
            assert item["id"] in pinned_reference_versions(db, product, owner["id"]).values()
            assert item["id"] not in pinned_reference_versions(db, "OTHER_PRODUCT", owner["id"]).values()
            assert all(row.is_active for row in db.query(Policyholder).filter_by(reference_version_id=item["id"]).all())
        finally:
            db.close()


def test_admin_suppression_submission_is_reviewed_by_operations() -> None:
    with TestClient(app) as client:
        admin_headers = {"Authorization": f"Bearer {_login(client)['access_token']}"}
        ops_login = _login_as(client, "ops@marketflow.local")
        ops_headers = {"Authorization": f"Bearer {ops_login['access_token']}"}
        source = next(item for item in client.get("/api/v1/reference-data", headers=admin_headers).json() if item["ref_type"] == "POLICYHOLDERS" and item["status"] == "PUBLISHED" and item["product_code"] is None)
        partners = client.get("/api/v1/partners", headers=admin_headers).json()
        owner = partners[0]
        submitted = client.post(
            "/api/v1/suppression-lists/from-database",
            headers=admin_headers,
            json={"source_reference_version_id": source["id"], "dataset_name": "Operations review example",
                  "partner_id": owner["id"], "product_code": owner["campaigns"][0]["product_code"]},
        )
        assert submitted.status_code == 201, submitted.text
        item = submitted.json()
        request_id = item["approval_request_id"]
        assert item["status"] == "VALIDATED"

        db = SessionLocal()
        try:
            partner_id = partners[1]["id"]
            scoped_ops = User(email="scoped-reviewer@example.test", full_name="Scoped Reviewer", password_hash=hash_password("MarketFlow!2026"), role="DATA_OPS", partner_id=partner_id)
            second_admin = User(email="second-admin@example.test", full_name="Second Admin", password_hash=hash_password("MarketFlow!2026"), role="ADMIN")
            db.add_all([scoped_ops, second_admin])
            db.commit()
        finally:
            db.close()
        scoped_headers = {"Authorization": f"Bearer {_login_as(client, 'scoped-reviewer@example.test')['access_token']}"}
        second_admin_headers = {"Authorization": f"Bearer {_login_as(client, 'second-admin@example.test')['access_token']}"}
        assert request_id not in {request["id"] for request in client.get("/api/v1/suppression-requests", headers=scoped_headers).json()}

        ops_requests = client.get("/api/v1/suppression-requests", headers=ops_headers)
        assert ops_requests.status_code == 200, ops_requests.text
        review = next(request for request in ops_requests.json() if request["id"] == request_id)
        assert review["maker_role"] == "ADMIN" and review["status"] == "PENDING"
        assert client.post(f"/api/v1/suppression-requests/{request_id}/decide", headers=admin_headers, json={"decision": "APPROVE", "comment": "Self approval"}).status_code == 403
        assert client.post(f"/api/v1/suppression-requests/{request_id}/decide", headers=second_admin_headers, json={"decision": "APPROVE", "comment": "Same role"}).status_code == 403
        assert client.post(f"/api/v1/suppression-requests/{request_id}/decide", headers=scoped_headers, json={"decision": "APPROVE", "comment": "Wrong scope"}).status_code == 403
        approved = client.post(f"/api/v1/suppression-requests/{request_id}/decide", headers=ops_headers, json={"decision": "APPROVE", "comment": "Database rows and global scope verified."})
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "APPROVED"
        db = SessionLocal()
        try:
            published = db.query(ReferenceVersion).filter_by(id=item["id"]).one()
            assert published.status == "PUBLISHED" and published.is_active
            assert published.published_by == db.query(User).filter_by(email="ops@marketflow.local").one().id
            assert item["id"] in pinned_reference_versions(db, owner["campaigns"][0]["product_code"], owner["id"]).values()
        finally:
            db.close()


def test_operations_can_reject_admin_suppression_submission() -> None:
    with TestClient(app) as client:
        admin_headers = {"Authorization": f"Bearer {_login(client)['access_token']}"}
        ops_headers = {"Authorization": f"Bearer {_login_as(client, 'ops@marketflow.local')['access_token']}"}
        source = next(item for item in client.get("/api/v1/reference-data", headers=admin_headers).json() if item["ref_type"] == "DECEASED" and item["status"] == "PUBLISHED" and item["product_code"] is None)
        submitted = client.post(
            "/api/v1/suppression-lists/from-database",
            headers=admin_headers,
            json={"source_reference_version_id": source["id"], "dataset_name": "Review rejection example"},
        )
        assert submitted.status_code == 201, submitted.text
        item = submitted.json()
        rejected = client.post(
            f"/api/v1/suppression-requests/{item['approval_request_id']}/decide",
            headers=ops_headers,
            json={"decision": "REJECT", "comment": "Needs a different source list."},
        )
        assert rejected.status_code == 200, rejected.text
        assert rejected.json()["status"] == "REJECTED"
        db = SessionLocal()
        try:
            version = db.query(ReferenceVersion).filter_by(id=item["id"]).one()
            assert version.status == "RETIRED" and not version.is_active
            assert item["id"] not in pinned_reference_versions(db, "ANY_PRODUCT").values()
        finally:
            db.close()


def test_legacy_product_exclusion_configuration_is_not_exposed() -> None:
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {_login(client)['access_token']}"}
        assert client.get("/api/v1/suppression-rules", headers=headers).status_code == 404
