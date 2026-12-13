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


def test_published_partner_pipeline_is_pinned_and_executes_member_match():
    from app.db.models import PipelineWidget, RecordLineage, RunPipeline

    with TestClient(app) as client:
        headers = _login(client, "admin@marketflow.local")
        partner, mapping = _partner_with_complete_layout(client, headers)
        url = f"/api/v1/pipelines/{partner['id']}"
        initial = client.get(url, headers=headers).json()
        assert [stage["name"] for stage in initial["stages"]] == [
            "Intake", "Validation", "Standardisation and hygiene", "Change of address",
            "Deduplication", "Suppression", "Error-rate tolerance checks",
            "Selection and scoring", "Output and reporting",
        ]
        widget = {"name": "Midwest state filter", "step": "STATE_FILTER",
                  "settings": {"mode": "include", "states": ["IL"]}}
        widget_draft = client.post(url + "/widgets/draft", headers=headers, json=widget).json()
        release = client.post(url + "/widgets/publish", headers=headers, json=widget).json()
        assert release["version"] > widget_draft["version"]
        plan = {"base_id": initial["id"], "steps": [
            "INTAKE", "VALIDATION", "HYGIENE", "CASS", "NCOA", "MATCH_KEY", "DEDUPLICATION", "MEMBER_MATCH",
            "STATE_FILTER", "SUPPRESSION", "TOLERANCE", "SELECTION", "OUTPUT",
        ], "member_action": "classify", "widgets": {"STATE_FILTER": release["id"]}}
        invalid = {**plan, "widgets": {"STATE_FILTER": widget_draft["id"]}}
        assert client.post(url + "/publish", headers=headers, json=invalid).status_code == 422
        assert client.post(url + "/validate", headers=headers, json={**plan, "steps": ["OUTPUT"]}).status_code == 422
        draft = client.post(url + "/draft", headers=headers, json=plan).json()
        assert draft["published_id"] == initial["published_id"]
        plan["base_id"] = draft["id"]
        published = client.post(url + "/publish", headers=headers, json=plan).json()
        values = {"first_name": "Alex", "last_name": "Policy", "address_1": "10 POLICY ST",
                  "city": "Chicago", "state": "IL", "zip": "60601", "dob": "1985-01-01",
                  "partner_customer_id": "POLICY-1001"}
        content = (",".join(mapping) + "\n" + ",".join(values.get(field, "") for field in mapping.values()) + "\n").encode()
        response = client.post("/api/v1/runs/upload", headers=headers,
            data={"partner_id": partner["id"], "campaign_id": partner["campaigns"][0]["id"], "received_date": "2026-12-09"},
            files={"file": ("designer.csv", content, "text/csv")})
        assert response.status_code == 202, response.text
        run_id = response.json()["run_id"]
        client.post(url + "/widgets/publish", headers=headers, json={**widget, "settings": {"mode": "exclude", "states": ["IL"]}}).raise_for_status()
        restore = {**plan, "widgets": initial["widgets"], "base_id": published["id"], "steps": initial["steps"]}
        assert client.post(url + "/publish", headers=headers, json=restore).status_code == 200
        # This fixture policyholder must pass the mandatory postal check.
        with SessionLocal() as db:
            content = b"address_std,city_std,state,zip5,zip4,dpv_status\n10 POLICY ST,CHICAGO,IL,60601,1234,DELIVERABLE\n"
            ref = ReferenceVersion(ref_type="CASS", version_number=9999, status="PUBLISHED", is_active=False,
                                   storage_uri=storage_client.put_bytes("tests/policy-cass.csv", content),
                                   checksum_sha256=storage_client.sha256_bytes(content), record_count=1)
            db.add(ref)
            db.flush()
            pinned = db.get(Run, run_id)
            pinned.reference_version_ids = {**pinned.reference_version_ids, "CASS": ref.id}
            db.commit()
        assert execute_pipeline(run_id)["status"] == "COMPLETED"
        report = client.get(f"/api/v1/runs/{run_id}/report", headers=headers)
        report.raise_for_status()
        assert [s["name"] for s in report.json()["stages"]] == [s["name"] for s in initial["stages"]]
        with SessionLocal() as db:
            assert db.get(RunPipeline, run_id).version_id == published["id"]
            assert db.get(PipelineWidget, (published["id"], "STATE_FILTER")).widget_id == release["id"]
            state_event = db.query(RecordLineage).filter_by(run_id=run_id, step_name="STATE_FILTER").one()
            assert state_event.status == "PASSED"
            metric_steps = [m.step_name for m in db.query(RunStepMetric).filter_by(run_id=run_id).order_by(RunStepMetric.id)]
            assert metric_steps == plan["steps"]
            lineage = db.query(RecordLineage).filter_by(run_id=run_id, step_name="MEMBER_MATCH").one()
            assert lineage.after_snapshot_json["stream"] == "MEMBER"

def test_pipeline_saves_existing_configuration_without_widget_publication():
    from app.db.models import PipelineConfiguration, RunPipeline, WidgetRelease

    with TestClient(app) as client:
        headers = _login(client, "admin@marketflow.local")
        partner, mapping = _partner_with_complete_layout(client, headers)
        url = f"/api/v1/pipelines/{partner['id']}"
        original = client.get(url, headers=headers).json()
        sources = original["configuration"]
        layout = next(item for item in sources["layouts"] if item["mapping"] == mapping)
        rule = next(item for item in sources["rulesets"] if item["version"] == sources["ruleset"])
        with SessionLocal() as db:
            releases = db.query(WidgetRelease).count()
        settings = {"INTAKE": {"layout_id": layout["id"]}, "HYGIENE": {"ruleset_id": rule["id"]}}
        payload = {"base_id": original["id"], "steps": original["steps"], "stage_settings": settings}
        saved = client.post(url + "/publish", headers=headers, json=payload)
        assert saved.status_code == 200, saved.text
        assert saved.json()["stage_settings"] == settings
        content = (",".join(mapping) + "\n" + ",".join("x" for _ in mapping) + "\n").encode()
        data = {"partner_id": partner["id"], "campaign_id": partner["campaigns"][0]["id"], "received_date": "2026-12-09"}
        files = {"file": ("bound-layout.csv", content, "text/csv")}
        assert client.post("/api/v1/runs/upload", headers=headers, data={**data, "layout_id": -1}, files=files).status_code == 409
        upload = client.post("/api/v1/runs/upload", headers=headers, data=data, files=files)
        assert upload.status_code == 202, upload.text
        with SessionLocal() as db:
            binding = db.get(RunPipeline, upload.json()["run_id"])
            assert db.get(PipelineConfiguration, binding.version_id).stages == settings
            assert upload.json()["layout_version_id"] == layout["id"]
            assert db.query(WidgetRelease).count() == releases
        restore = {"base_id": saved.json()["id"], "steps": original["steps"], "stage_settings": original["stage_settings"]}
        client.post(url + "/publish", headers=headers, json=restore).raise_for_status()

def test_member_population_adds_unique_members_and_combines_holdings():
    from app.db.models import RecordLineage, RunInstructions

    with TestClient(app) as client:
        headers = _login(client, "admin@marketflow.local")
        partner, mapping = _partner_with_complete_layout(client, headers)
        url = f"/api/v1/pipelines/{partner['id']}"
        files_url = f"/api/v1/config-files/member-populations/{partner['id']}"
        original = client.get(url, headers=headers).json()
        csv = ("member_id,product_code,first_name,last_name,address_1,city,state,zip,dob\n"
               "M1,A,Ava,Fielding,100 Main St,Chicago,IL,60601,1980-01-01\n"
               "M1,B,Ava,Fielding,100 Main St,Chicago,IL,60601,1980-01-01\n"
               "M2,C,Sam,West,100 Main St,Chicago,IL,60601,1980-01-01\n")
        source = client.post(files_url, headers=headers, files={"file": ("members.csv", csv, "text/csv")}).json()
        campaign = partner["campaigns"][0]["id"]
        def publish_file(kind, csv):
            endpoint = f"/api/v1/config-files/{kind}/{partner['id']}"
            result = client.post(endpoint, headers=headers, files={"file": (kind+".csv", csv, "text/csv")})
            result.raise_for_status()
            source_id = result.json()["id"]
            client.post(f"{endpoint}/{source_id}/publish", headers=headers).raise_for_status()
            return source_id
        media = publish_file("media-links", f"campaign_id,media_code,package_code,offer_code\n{campaign},SPRING,LETTER,OFFER1\n")
        seed = publish_file("seed-addresses", "first_name,last_name,address_1,city,state,zip,dob\nTaylor,Copy,100 Main St Apartment 4B,Chicago,IL,60601,1980-01-01\n")
        steps = ["INTAKE", "VALIDATION", "HYGIENE", "CASS", "NCOA", "MATCH_KEY", "MEDIA_LINK", "UNIVERSE", "DEDUPLICATION", "MEMBER_MATCH", "SUPPRESSION", "TOLERANCE", "SEED_BUILD", "SELECTION", "SPOKEN_KEY", "OUTPUT"]
        payload = {"base_id": original["id"], "steps": steps, "stage_settings": {"UNIVERSE": {"population_id": source["id"]}}}
        payload["stage_settings"].update({"MEDIA_LINK": {"media_id": media}, "SPOKEN_KEY": {"prefix": "TEST-"},
                                          "SEED_BUILD": {"seed_id": seed, "quantity": 1, "interval": 2, "cap_mode": "inside"}})
        assert client.post(url + "/publish", headers=headers, json=payload).status_code == 422
        client.post(f"{files_url}/{source['id']}/publish", headers=headers).raise_for_status()
        published = client.post(url + "/publish", headers=headers, json=payload)
        published.raise_for_status()
        values = dict(first_name="Ava", last_name="Fielding", address_1="100 Main St", city="Chicago", state="IL",
                      zip="60601", dob="1980-01-01", partner_customer_id="TEST-1")
        content = ",".join(mapping) + "\n" + ",".join(values.get(f, "") for f in mapping.values()) + "\n"
        csi_url = f"/api/v1/client-instructions/{partner['id']}"
        previous = client.get(csi_url, headers=headers).json()
        csi = client.post(csi_url + "/publish", headers=headers,
                          json={"base_id": previous["id"], "state_mode": "pipeline", "ncoa_months": 12})
        csi.raise_for_status()
        run = client.post("/api/v1/runs/upload", headers=headers,
                          data={"partner_id": partner["id"], "campaign_id": partner["campaigns"][0]["id"], "received_date": "2026-12-09"},
                          files={"file": ("universe.csv", content, "text/csv")})
        run.raise_for_status()
        run_id = run.json()["run_id"]
        client.post(url + "/publish", headers=headers, json={**original, "base_id": published.json()["id"]}).raise_for_status()
        client.post(csi_url + "/publish", headers=headers,
                    json={"base_id": csi.json()["id"], **previous["flags"]}).raise_for_status()
        outcome = execute_pipeline(run_id)
        with SessionLocal() as db:
            assert outcome["status"] == "COMPLETED", [
                (m.step_name, m.in_count, m.rejected_count, m.tolerance_status)
                for m in db.query(RunStepMetric).filter_by(run_id=run_id).order_by(RunStepMetric.id)]
            assert db.get(RunInstructions, run_id).instructions_id == csi.json()["id"]
            decisions = [x.after_snapshot_json for x in db.query(RecordLineage).filter_by(run_id=run_id, step_name="MEMBER_MATCH")]
            assert sorted((d["member_ids"], d["known_products"]) for d in decisions if d["stream"] == "MEMBER") == [(["M1"], ["A", "B"]), (["M2"], ["C"])]
            import csv as csv_module
            import io
            output = storage_client.get_bytes(db.get(Run, run_id).mail_file_uri).decode()
            mailed = list(csv_module.DictReader(io.StringIO(output)))
            assert any(r["last_name"].upper() == "COPY" and r["address_1"] == "100 MAIN ST APT 4B" for r in mailed)
            assert all(r["spoken_key"].startswith("TEST-") and r["offer_code"] == "OFFER1" for r in mailed)
            assert len({r["spoken_key"] for r in mailed}) == len(mailed)


def test_widget_one_checks_preview_upload_and_worker_using_published_layout():
    from app.services.pipeline_execution import _load_input
    from app.services.file_intake import policy_for

    with TestClient(app) as client:
        auth = _login(client, "admin@marketflow.local")
        partner, mapping = _partner_with_complete_layout(client, auth)
        pid = partner["id"]
        original_id = partner["layout"]["id"]
        checks = {"filename_pattern": "NWL_PROSPECTS_YYYYMMDD.csv", "delimiter": "|", "encoding": "cp1252",
                  "expected_columns": len(mapping), "max_size_mb": 1}
        payload = {"file_format": "CSV", "column_map_json": mapping, "intake": checks}
        layout = client.put(f"/api/v1/partners/{pid}/layout", headers=auth, json=payload)
        layout.raise_for_status()
        lid = layout.json()["layout_id"]
        expected_name = f"{partner['name']} v{partner['layout']['version'] + 1}"
        assert layout.json()["name"] == partner["name"]
        assert layout.json()["display_name"] == expected_name
        try:
            name = "NWL_PROSPECTS_20261212.csv"
            header = "|".join([*mapping, "unmapped_a", "unmapped_b", "unmapped_c"])
            row = "|".join([*("Andr\u00e9" if field == "first_name" else "value" for field in mapping.values()), "one", "two", "three"])
            good = (header + "\n" + row + "\n").encode("cp1252")
            with SessionLocal() as db:
                original_campaign = db.get(Campaign, partner["campaigns"][0]["id"])
                alternate = Campaign(partner_id=pid, name="Another product", product_code="OTHER_PRODUCT",
                                     max_mail_quantity=10, control_group_pct=0, drop_date="2026-12-12",
                                     target_states_json=original_campaign.target_states_json or [])
                db.add(alternate)
                db.commit()
            data = {"partner_id": pid, "campaign_id": partner["campaigns"][0]["id"], "product_code": "OTHER_PRODUCT",
                    "received_date": "2026-12-12"}
            for bad_name, content, reason in [
                ("other.csv", good, "filename"), ("NWL_PROSPECTS_20260230.csv", good, "filename"),
                (name, good.replace(b"|", b","), "mapped columns"), (name, good + b"short|row\n", "columns"),
                (name, b"x" * (1024 * 1024 + 1), "maximum"), (name, good.replace(b"value", b"\x81"), "decoded"),
            ]:
                for action in ("inspect-layout", "upload"):
                    result = client.post("/api/v1/runs/" + action, headers=auth, data=data,
                                         files={"file": (bad_name, content, "text/csv")})
                    assert result.status_code == 400 and reason in result.json()["detail"], result.text
            files = {"file": (name, good, "text/csv")}
            preview = client.post("/api/v1/runs/inspect-layout", headers=auth, data=data, files=files)
            assert preview.json()["selected_layout_id"] == lid, preview.text
            assert preview.json()["matching_layouts"][0]["display_name"] == expected_name
            run = client.post("/api/v1/runs/upload", headers=auth, data=data, files=files)
            assert run.status_code == 202, run.text
            with SessionLocal() as db:
                saved = db.get(Run, run.json()["run_id"])
                published = db.get(PartnerLayout, saved.layout_version_id)
                assert published.id == lid
                assert saved.product_code == "OTHER_PRODUCT"
                assert _load_input(saved, published, policy_for(db, published))[0]["first_name"] == "Andr\u00e9"
        finally:
            with SessionLocal() as db:
                db.get(PartnerLayout, lid).is_active = False
                db.get(PartnerLayout, original_id).is_active = True
                db.commit()
