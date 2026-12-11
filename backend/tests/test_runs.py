import uuid
import json

from fastapi.testclient import TestClient

from app.main import app
from app.services.storage import storage_client
from app.services.rulesets import published_ruleset_for
from app.db.session import SessionLocal
from app.db.models import Campaign, Partner, PartnerLayout, ProspectRecord, ReferenceVersion, Run, RunStepMetric
from app.api.v1.runs import _suggest_layout
from app.services.pipeline_execution import execute_pipeline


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


def test_unfamiliar_partner_headers_produce_reviewable_layout_draft() -> None:
    columns = ["ApplicantGiven", "ApplicantFamily", "ResidenceLine", "TownName", "RegionCode", "PostalFive", "BirthDateValue", "BankRecordKey"]
    expected = dict(zip(columns, ["first_name", "last_name", "address_1", "city", "state", "zip", "dob", "partner_customer_id"]))
    assert _suggest_layout(columns) == (expected, [])
    with TestClient(app) as client:
        headers = _login(client, "admin@marketflow.local")
        partner, _ = _partner_with_complete_layout(client, headers)
        response = client.post(
            "/api/v1/runs/inspect-layout",
            headers=headers,
            data={"partner_id": str(partner["id"])},
            files={"file": ("unmapped-partner-layout-test.csv", (",".join(columns) + "\nAva,Stone,1 Main St,Chicago,IL,60601,1980-01-01,TEST-001\n").encode(), "text/csv")},
        )
        assert response.status_code == 200, response.text
        assert response.json()["suggested_mapping"] == expected
        assert response.json()["selected_layout_id"] is None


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


def test_admin_preview_and_explicit_layout_are_pinned_to_run() -> None:
    with TestClient(app) as client:
        headers = _login(client, "admin@marketflow.local")
        partner, mapping = _partner_with_complete_layout(client, headers)
        columns = list(mapping)
        values = {"first_name": "Ava", "last_name": "Stone", "address_1": "1 Main St", "city": "Chicago", "state": "IL", "zip": "60601"}
        content = (",".join(columns) + "\n" + ",".join(values.get(mapping[column], "") for column in columns) + "\n").encode()
        db = SessionLocal()
        try:
            reusable = PartnerLayout(partner_id=partner["id"], version=9999, file_format="CSV", column_map_json=mapping, is_active=True)
            db.add(reusable)
            db.commit()
            layout_id = reusable.id
        finally:
            db.close()
        preview = client.post("/api/v1/runs/inspect-layout", headers=headers, data={"partner_id": str(partner["id"])}, files={"file": ("preview.csv", content, "text/csv")})
        assert preview.status_code == 200, preview.text
        assert layout_id in {item["id"] for item in preview.json()["matching_layouts"]}
        wrong_headers = b"UNRELATED,ANOTHER\nvalue,value\n"
        invalid = client.post("/api/v1/runs/upload", headers=headers, data={"partner_id": str(partner["id"]), "campaign_id": str(partner["campaigns"][0]["id"]), "received_date": "2026-12-09", "layout_id": str(layout_id)}, files={"file": ("wrong-headers.csv", wrong_headers, "text/csv")})
        assert invalid.status_code == 400
        response = client.post("/api/v1/runs/upload", headers=headers, data={"partner_id": str(partner["id"]), "campaign_id": str(partner["campaigns"][0]["id"]), "received_date": "2026-12-09", "layout_id": str(layout_id)}, files={"file": (f"pinned-{uuid.uuid4().hex}.csv", content, "text/csv")})
        assert response.status_code == 202, response.text
        assert response.json()["layout_version_id"] == layout_id
        db = SessionLocal()
        try:
            reusable = db.query(PartnerLayout).filter_by(id=layout_id).one()
            reusable.is_active = False
            db.commit()
            assert db.query(Run).filter_by(id=response.json()["run_id"]).one().layout_version_id == layout_id
        finally:
            db.close()
        mismatch = client.post("/api/v1/runs/upload", headers=headers, data={"partner_id": str(partner["id"]), "campaign_id": str(partner["campaigns"][0]["id"]), "received_date": "2026-12-09", "layout_id": str(layout_id)}, files={"file": ("mismatch.csv", content, "text/csv")})
        assert mismatch.status_code == 400


def test_worker_uses_pinned_reusable_layout_for_partner_without_own_layout() -> None:
    with TestClient(app) as client:
        headers = _login(client, "admin@marketflow.local")
        source_partner, mapping = _partner_with_complete_layout(client, headers)
        db = SessionLocal()
        try:
            target = Partner(code=f"PINNED_{uuid.uuid4().hex[:10]}", name="Pinned Layout Test")
            db.add(target)
            db.flush()
            campaign = Campaign(partner_id=target.id, name="Pinned Layout Campaign", product_code="PINNED_TEST", max_mail_quantity=100, control_group_pct=0, drop_date="2027-01-01")
            db.add(campaign)
            db.commit()
            target_id, campaign_id = target.id, campaign.id
            source_layout_id = source_partner["layout"]["id"]
        finally:
            db.close()
        columns = list(mapping)
        values = {"first_name": "Ava", "last_name": "Stone", "address_1": "100 Main St", "city": "Chicago", "state": "IL", "zip": "60601"}
        content = (",".join(columns) + "\n" + ",".join(values.get(mapping[column], "") for column in columns) + "\n").encode()
        response = client.post(
            "/api/v1/runs/upload", headers=headers,
            data={"partner_id": str(target_id), "campaign_id": str(campaign_id), "received_date": "2026-12-09", "layout_id": str(source_layout_id)},
            files={"file": (f"pinned-worker-{uuid.uuid4().hex}.csv", content, "text/csv")},
        )
        assert response.status_code == 202, response.text
        run_id = response.json()["run_id"]
        execute_pipeline(run_id)
        db = SessionLocal()
        try:
            record = db.query(ProspectRecord).filter_by(run_id=run_id).one()
            validation = db.query(RunStepMetric).filter_by(run_id=run_id, step_name="VALIDATION").one()
            assert record.first_name == "Ava"
            assert record.address_1 == "100 MAIN ST"
            assert validation.passed_count == 1
            assert db.query(PartnerLayout).filter_by(partner_id=target_id).count() == 0
        finally:
            db.close()


def test_admin_selects_approved_suppression_lists_for_one_run() -> None:
    with TestClient(app) as client:
        admin_headers = _login(client, "admin@marketflow.local")
        ops_headers = _login(client, "ops@marketflow.local")
        partner, mapping = _partner_with_complete_layout(client, admin_headers)
        campaign = partner["campaigns"][0]
        product = campaign["product_code"].strip().upper()
        db = SessionLocal()
        try:
            global_policy = db.query(ReferenceVersion).filter_by(ref_type="POLICYHOLDERS", status="PUBLISHED").first()
            deceased = db.query(ReferenceVersion).filter_by(ref_type="DECEASED", product_code=None, status="PUBLISHED").first()
            do_not_mail = db.query(ReferenceVersion).filter_by(ref_type="DO_NOT_MAIL", product_code=None, status="PUBLISHED").first()
            assert global_policy and deceased and do_not_mail
            scoped = ReferenceVersion(ref_type="POLICYHOLDERS", product_code=product, dataset_name="RUN TEST", version_number=9991, storage_uri="s3://test/run-list", checksum_sha256="c" * 64, status="PUBLISHED", is_active=True)
            other_product = ReferenceVersion(ref_type="POLICYHOLDERS", product_code="OTHER_PRODUCT", dataset_name="OTHER", version_number=9992, storage_uri="s3://test/other-list", checksum_sha256="d" * 64, status="PUBLISHED", is_active=True)
            pending = ReferenceVersion(ref_type="PRIOR_RESPONDERS", product_code=product, dataset_name="PENDING", version_number=9993, storage_uri="s3://test/pending", checksum_sha256="e" * 64, status="VALIDATED", is_active=False)
            db.add_all([scoped, other_product, pending])
            db.commit()
            scoped_id, other_id, pending_id = scoped.id, other_product.id, pending.id
            global_policy_id, deceased_id, do_not_mail_id = global_policy.id, deceased.id, do_not_mail.id
        finally:
            db.close()

        values = {"first_name": "Ava", "last_name": "Stone", "address_1": "1 Main St", "city": "Chicago", "state": "IL", "zip": "60601"}
        columns = list(mapping.keys())
        content = (",".join(columns) + "\n" + ",".join(values.get(mapping[column], "") for column in columns) + "\n").encode()

        def submit(headers: dict, selected_ids: list[int]):
            return client.post(
                "/api/v1/runs/upload",
                headers=headers,
                data={"partner_id": str(partner["id"]), "campaign_id": str(campaign["id"]), "received_date": "2026-12-09", "suppression_list_ids": json.dumps(selected_ids)},
                files={"file": (f"selected-{uuid.uuid4().hex}.csv", content, "text/csv")},
            )

        assert submit(ops_headers, [scoped_id]).status_code == 202
        assert submit(admin_headers, [other_id]).status_code == 400
        assert submit(admin_headers, [pending_id]).status_code == 400
        assert submit(admin_headers, [deceased_id]).status_code == 400
        default = client.post(
            "/api/v1/runs/upload", headers=admin_headers,
            data={"partner_id": str(partner["id"]), "campaign_id": str(campaign["id"]), "received_date": "2026-12-09"},
            files={"file": (f"default-{uuid.uuid4().hex}.csv", content, "text/csv")},
        )
        assert default.status_code == 202, default.text
        assert deceased_id in default.json()["reference_version_ids"].values()
        assert do_not_mail_id in default.json()["reference_version_ids"].values()
        assert scoped_id not in default.json()["reference_version_ids"].values()
        assert global_policy_id not in default.json()["reference_version_ids"].values()
        response = submit(admin_headers, [scoped_id])
        assert response.status_code == 202, response.text
        pinned = response.json()["reference_version_ids"]
        assert scoped_id in pinned.values()
        assert deceased_id in pinned.values()
        assert do_not_mail_id in pinned.values()
        assert global_policy_id not in pinned.values()
        assert other_id not in pinned.values()
        assert pending_id not in pinned.values()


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
        assert summary["product_code"] == campaign["product_code"]
        assert summary["run_number"] >= 1
        unfiltered = client.get("/api/v1/runs", headers=headers)
        assert unfiltered.status_code == 200, unfiltered.text
        assert next(item for item in unfiltered.json() if item["run_id"] == run_id)["run_number"] == summary["run_number"]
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
