"""Synthetic Acxiom-style reference sources use object storage and versioned DB rows."""

import hashlib
import asyncio
import io

import pytest
from fastapi import HTTPException, UploadFile

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import ApprovalRequest, Campaign, DeceasedRecord, DoNotMailRecord, InactiveBankCustomer, Partner, ReferenceVersion, Run, User, UserPartnerAccess
from app.db.seed import consolidate_global_suppression_sources, seed_synthetic_acxiom_data
from app.db.session import Base
from app.api.v1.configuration import SuppressionDecision, decide_suppression_request, publish_reference_data, upload_reference_data
from app.services.storage import storage_client
from app.services.suppression import find_suppression_reasons
from app.services.reference_scope import pinned_reference_versions
from app.api.v1.sandbox import _historical_exclusion_keys


def _session(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    objects = {}

    def put_bytes(key, data):
        objects[key] = data
        return f"s3://marketflow-test/{key}"

    monkeypatch.setattr(storage_client, "put_bytes", put_bytes)
    return sessionmaker(bind=engine)(), objects, engine


def test_synthetic_sources_are_versioned_and_idempotent(monkeypatch) -> None:
    db, objects, engine = _session(monkeypatch)
    try:
        seed_synthetic_acxiom_data(db)
        seed_synthetic_acxiom_data(db)

        versions = db.query(ReferenceVersion).filter(ReferenceVersion.ref_type.in_(("DECEASED", "DO_NOT_MAIL"))).all()
        assert len(versions) == 2
        assert all(item.status == "PUBLISHED" and item.is_active for item in versions)
        assert all(item.storage_uri.startswith("s3://marketflow-test/reference/") for item in versions)
        assert all(item.checksum_sha256 == hashlib.sha256(objects[item.storage_uri.removeprefix("s3://marketflow-test/")]).hexdigest() for item in versions)
        assert db.query(DeceasedRecord).count() == 5
        assert db.query(DoNotMailRecord).count() == 5
        assert find_suppression_reasons(db, {"first_name": "Jordan", "last_name": "Deceased", "address_1": "20 MEMORIAL ST", "zip": "43215"}) == ["SUPP_DECEASED"]
        assert find_suppression_reasons(db, {"first_name": "Morgan", "last_name": "Optout", "address_1": "40 OPT OUT RD", "zip": "43215"}) == ["SUPP_DO_NOT_MAIL"]
    finally:
        db.close()
        engine.dispose()


def test_legacy_global_lists_are_consolidated_without_losing_historical_matches(monkeypatch) -> None:
    db, _, engine = _session(monkeypatch)
    try:
        first = ReferenceVersion(ref_type="DECEASED", dataset_name="LEGACY", version_number=1, storage_uri="database://old/1", checksum_sha256="a" * 64, status="PUBLISHED", is_active=True)
        second = ReferenceVersion(ref_type="DECEASED", product_code="LIFE", dataset_name="PRODUCT", version_number=2, storage_uri="database://old/2", checksum_sha256="b" * 64, status="PUBLISHED", is_active=True)
        db.add_all([first, second])
        db.flush()
        db.add_all([
            DeceasedRecord(reference_version_id=first.id, first_name="Alice", last_name="Match", address_std="1 MAIN ST", zip5="10001", match_key="ALICE|MATCH|1 MAIN ST|10001", is_active=True),
            DeceasedRecord(reference_version_id=second.id, first_name="Bob", last_name="Match", address_std="2 MAIN ST", zip5="10002", match_key="BOB|MATCH|2 MAIN ST|10002", is_active=True),
        ])
        db.commit()
        old_id = first.id
        consolidate_global_suppression_sources(db)
        consolidate_global_suppression_sources(db)
        active = db.query(ReferenceVersion).filter_by(ref_type="DECEASED", status="PUBLISHED", is_active=True).all()
        assert len(active) == 1
        assert active[0].product_code is None and active[0].record_count == 2
        assert pinned_reference_versions(db, "AUTO") == {"DECEASED:GLOBAL:LIST:GLOBAL": active[0].id}
        historical_run = Run(reference_version_ids={"DECEASED:GLOBAL:LIST:LEGACY": old_id})
        assert "ALICE|MATCH|1 MAIN ST|10001" in _historical_exclusion_keys(db, historical_run)
    finally:
        db.close()
        engine.dispose()


def test_existing_uploaded_version_stays_active(monkeypatch) -> None:
    db, _, engine = _session(monkeypatch)
    try:
        uploaded = ReferenceVersion(ref_type="DECEASED", version_number=1, storage_uri="s3://marketflow-test/uploaded.csv", checksum_sha256="a" * 64, original_file_name="uploaded.csv", status="PUBLISHED", is_active=True)
        admin = User(email="admin@example.test", full_name="Admin", password_hash="unused", role="ADMIN")
        db.add_all([uploaded, admin])
        db.flush()
        db.add(DeceasedRecord(reference_version_id=uploaded.id, first_name="Old", last_name="Match", address_std="1 OLD ST", zip5="10001", match_key="OLD|MATCH|1 OLD ST|10001", is_active=True))
        db.commit()
        seed_synthetic_acxiom_data(db)

        staged = db.query(ReferenceVersion).filter(ReferenceVersion.ref_type == "DECEASED", ReferenceVersion.version_number == 2).one()
        assert uploaded.status == "PUBLISHED" and uploaded.is_active
        assert staged.status == "VALIDATED" and not staged.is_active
        assert db.query(DeceasedRecord).filter_by(reference_version_id=staged.id, is_active=True).count() == 0

        with pytest.raises(HTTPException) as direct_publish:
            publish_reference_data(staged.id, admin=admin, db=db)
        assert direct_publish.value.status_code == 409
        assert uploaded.status == "PUBLISHED" and uploaded.is_active
        assert db.query(DeceasedRecord).filter_by(reference_version_id=staged.id, is_active=True).count() == 0
        assert find_suppression_reasons(db, {"first_name": "Old", "last_name": "Match", "address_1": "1 OLD ST", "zip": "10001"}, reference_version_ids={"DECEASED": uploaded.id}) == ["SUPP_DECEASED"]
    finally:
        db.close()
        engine.dispose()


def test_legacy_database_only_seed_is_replaced_without_deleting_history(monkeypatch) -> None:
    db, _, engine = _session(monkeypatch)
    try:
        old = ReferenceVersion(ref_type="DO_NOT_MAIL", version_number=1, storage_uri="database://do_not_mail/v1", checksum_sha256="b" * 64, original_file_name="do_not_mail-backend-v1", status="PUBLISHED", is_active=True)
        db.add(old)
        db.flush()
        db.add(DoNotMailRecord(reference_version_id=old.id, first_name="Old", last_name="Match", address_std="1 OLD ST", zip5="10001", match_key="OLD|MATCH|1 OLD ST|10001", is_active=True))
        db.commit()

        seed_synthetic_acxiom_data(db)
        current = db.query(ReferenceVersion).filter_by(ref_type="DO_NOT_MAIL", version_number=2).one()
        assert old.status == "RETIRED" and not old.is_active
        assert current.status == "PUBLISHED" and current.is_active
        assert db.query(DoNotMailRecord).filter_by(reference_version_id=old.id).count() == 1
        assert find_suppression_reasons(db, {"first_name": "Old", "last_name": "Match", "address_1": "1 OLD ST", "zip": "10001"}, reference_version_ids={"DO_NOT_MAIL": old.id}) == ["SUPP_DO_NOT_MAIL"]
    finally:
        db.close()
        engine.dispose()


def test_admin_upload_requires_operations_to_approve(monkeypatch) -> None:
    db, _, engine = _session(monkeypatch)
    try:
        maker = User(email="maker@example.test", full_name="Maker", password_hash="unused", role="ADMIN")
        checker = User(email="checker@example.test", full_name="Checker", password_hash="unused", role="DATA_OPS")
        partner = Partner(code="CHECKER_SCOPE", name="Checker Scope")
        db.add_all([maker, checker, partner])
        db.flush()
        checker.partner_accesses.append(UserPartnerAccess(partner_id=partner.id))
        db.commit()
        content = b"first_name,last_name,address_std,zip5,date_of_death\nTest,Person,1 MAIN ST,60601,2024-01-01\n"
        result = asyncio.run(upload_reference_data(
            "DECEASED",
            file=UploadFile(filename="deceased-upload.csv", file=io.BytesIO(content)),
            effective_from=None,
            partner_id=None,
            product_code=None,
            dataset_name=None,
            current_user=maker,
            db=db,
        ))
        assert result["approval_status"] == "PENDING"
        assert db.query(ApprovalRequest).filter_by(id=result["approval_request_id"]).one().maker_id == maker.id
        with pytest.raises(HTTPException) as direct_publish:
            publish_reference_data(result["id"], admin=maker, db=db)
        assert direct_publish.value.status_code == 409
        with pytest.raises(HTTPException) as self_approve:
            decide_suppression_request(result["approval_request_id"], SuppressionDecision(decision="APPROVE", comment="Looks good"), reviewer=maker, db=db)
        assert self_approve.value.status_code == 403
        assert db.query(ReferenceVersion).filter_by(id=result["id"]).one().status == "VALIDATED"
        decided = decide_suppression_request(result["approval_request_id"], SuppressionDecision(decision="APPROVE", comment="Checked"), reviewer=checker, db=db)
        assert decided["status"] == "APPROVED"
        assert db.query(ReferenceVersion).filter_by(id=result["id"]).one().status == "PUBLISHED"
    finally:
        db.close()
        engine.dispose()


def test_product_list_is_pinned_only_for_matching_product(monkeypatch) -> None:
    db, _, engine = _session(monkeypatch)
    try:
        global_version = ReferenceVersion(ref_type="DECEASED", version_number=1, storage_uri="s3://test/global", checksum_sha256="a" * 64, status="PUBLISHED", is_active=True)
        product_version = ReferenceVersion(ref_type="DECEASED", product_code="LIFE", version_number=2, storage_uri="s3://test/life", checksum_sha256="b" * 64, status="VALIDATED", is_active=False)
        admin = User(email="product-admin@example.test", full_name="Admin", password_hash="unused", role="ADMIN")
        db.add_all([global_version, product_version, admin])
        db.flush()
        db.add_all([
            DeceasedRecord(reference_version_id=global_version.id, first_name="Global", last_name="Match", address_std="1 MAIN ST", zip5="10001", match_key="GLOBAL|MATCH|1 MAIN ST|10001", is_active=True),
            DeceasedRecord(reference_version_id=product_version.id, first_name="Product", last_name="Match", address_std="2 MAIN ST", zip5="10002", match_key="PRODUCT|MATCH|2 MAIN ST|10002", is_active=False),
        ])
        db.commit()
        with pytest.raises(HTTPException) as scoped_publish:
            publish_reference_data(product_version.id, admin=admin, db=db)
        assert scoped_publish.value.status_code == 409
        assert global_version.status == "PUBLISHED" and global_version.is_active
        life = pinned_reference_versions(db, "LIFE")
        auto = pinned_reference_versions(db, "AUTO")
        assert life == {"DECEASED": global_version.id}
        assert auto == {"DECEASED": global_version.id}
        product_record = {"first_name": "Product", "last_name": "Match", "address_1": "2 MAIN ST", "zip": "10002"}
        global_record = {"first_name": "Global", "last_name": "Match", "address_1": "1 MAIN ST", "zip": "10001"}
        assert find_suppression_reasons(db, product_record, product_code="LIFE", reference_version_ids=life) == []
        assert find_suppression_reasons(db, product_record, product_code="AUTO", reference_version_ids=auto) == []
        assert find_suppression_reasons(db, global_record, product_code="AUTO", reference_version_ids=auto) == ["SUPP_DECEASED"]
        product_version.is_active = False
        product_version.status = "RETIRED"
        db.commit()
        assert find_suppression_reasons(db, product_record, product_code="LIFE", reference_version_ids={"DECEASED:LIFE": product_version.id}) == ["SUPP_DECEASED"]
    finally:
        db.close()
        engine.dispose()


def test_product_upload_uses_campaign_code_and_approval(monkeypatch) -> None:
    db, _, engine = _session(monkeypatch)
    try:
        maker = User(email="ops-product@example.test", full_name="Ops", password_hash="unused", role="DATA_OPS")
        checker = User(email="admin-product@example.test", full_name="Admin", password_hash="unused", role="ADMIN")
        partner = Partner(code="TEST_BANK", name="Test Bank")
        db.add_all([maker, checker, partner])
        db.flush()
        db.add(Campaign(partner_id=partner.id, name="Life campaign", product_code="LIFE", max_mail_quantity=100, control_group_pct=0, drop_date="2027-01-01"))
        db.commit()
        content = b"first_name,last_name,address_std,zip5\nProduct,Match,2 MAIN ST,10002\n"
        with pytest.raises(HTTPException) as missing_product:
            asyncio.run(upload_reference_data("DO_NOT_MAIL", file=UploadFile(filename="test.csv", file=io.BytesIO(content)), effective_from=None, partner_id=None, product_code="OTHER", dataset_name=None, current_user=maker, db=db))
        assert missing_product.value.status_code == 400
        with pytest.raises(HTTPException) as scoped_upload:
            asyncio.run(upload_reference_data("DO_NOT_MAIL", file=UploadFile(filename="test.csv", file=io.BytesIO(content)), effective_from=None, partner_id=None, product_code="life", dataset_name=None, current_user=maker, db=db))
        assert scoped_upload.value.status_code == 400
        result = asyncio.run(upload_reference_data("DO_NOT_MAIL", file=UploadFile(filename="test.csv", file=io.BytesIO(content)), effective_from=None, partner_id=None, product_code=None, dataset_name=None, current_user=maker, db=db))
        assert result["product_code"] is None and result["dataset_name"] == "GLOBAL"
        assert result["approval_status"] == "PENDING"
        assert pinned_reference_versions(db, "LIFE") == {}
        decided = decide_suppression_request(result["approval_request_id"], SuppressionDecision(decision="APPROVE", comment="Approved for LIFE"), reviewer=checker, db=db)
        assert decided["status"] == "APPROVED"
        assert pinned_reference_versions(db, "LIFE") == {"DO_NOT_MAIL:GLOBAL:LIST:GLOBAL": result["id"]}
        assert pinned_reference_versions(db, "AUTO") == {"DO_NOT_MAIL:GLOBAL:LIST:GLOBAL": result["id"]}
    finally:
        db.close()
        engine.dispose()


def test_multiple_named_lists_are_additive_and_versioned(monkeypatch) -> None:
    db, _, engine = _session(monkeypatch)
    try:
        maker = User(email="list-maker@example.test", full_name="Ops", password_hash="unused", role="DATA_OPS")
        checker = User(email="list-checker@example.test", full_name="Admin", password_hash="unused", role="ADMIN")
        db.add_all([maker, checker])
        db.commit()

        def add_list(name: str, person: str) -> int:
            content = f"first_name,last_name,address_std,zip5\n{person},Match,1 MAIN ST,10001\n".encode()
            uploaded = asyncio.run(upload_reference_data(
                "DO_NOT_MAIL",
                file=UploadFile(filename=f"{name.lower()}.csv", file=io.BytesIO(content)),
                effective_from=None,
                partner_id=None,
                product_code=None,
                dataset_name=name,
                current_user=maker,
                db=db,
            ))
            decide_suppression_request(
                uploaded["approval_request_id"],
                SuppressionDecision(decision="APPROVE", comment="Verified list"),
                reviewer=checker,
                db=db,
            )
            return uploaded["id"]

        first_id = add_list("SOURCE A", "Alice")
        second_id = add_list("SOURCE B", "Bob")
        old_pins = pinned_reference_versions(db, "LIFE")
        assert old_pins == {"DO_NOT_MAIL:GLOBAL:LIST:GLOBAL": second_id}
        alice = {"first_name": "Alice", "last_name": "Match", "address_1": "1 MAIN ST", "zip": "10001"}
        bob = {"first_name": "Bob", "last_name": "Match", "address_1": "1 MAIN ST", "zip": "10001"}
        matched_versions: dict[str, list[int]] = {}
        assert find_suppression_reasons(db, alice, product_code="LIFE", reference_version_ids={"DO_NOT_MAIL:GLOBAL:LIST:GLOBAL": first_id}, matched_reference_versions=matched_versions) == ["SUPP_DO_NOT_MAIL"]
        assert matched_versions == {"SUPP_DO_NOT_MAIL": [first_id]}
        assert find_suppression_reasons(db, bob, product_code="LIFE", reference_version_ids=old_pins) == ["SUPP_DO_NOT_MAIL"]

        replacement_id = add_list("SOURCE A", "Carol")
        new_pins = pinned_reference_versions(db, "LIFE")
        assert new_pins == {"DO_NOT_MAIL:GLOBAL:LIST:GLOBAL": replacement_id}
        assert db.query(ReferenceVersion).filter_by(id=first_id).one().status == "RETIRED"
        assert db.query(ReferenceVersion).filter_by(id=second_id).one().status == "RETIRED"
        assert find_suppression_reasons(db, alice, product_code="LIFE", reference_version_ids={"DO_NOT_MAIL:GLOBAL:LIST:GLOBAL": first_id}) == ["SUPP_DO_NOT_MAIL"]
        assert find_suppression_reasons(db, bob, product_code="LIFE", reference_version_ids=old_pins) == ["SUPP_DO_NOT_MAIL"]
        assert find_suppression_reasons(db, bob, product_code="LIFE", reference_version_ids=new_pins) == []
    finally:
        db.close()
        engine.dispose()


def test_hidden_inactive_bank_list_is_not_used_by_new_runs_but_old_run_can_replay(monkeypatch) -> None:
    db, _, engine = _session(monkeypatch)
    try:
        old = ReferenceVersion(ref_type="INACTIVE_BANK_CUSTOMERS", version_number=1, storage_uri="s3://test/old", checksum_sha256="f" * 64, status="PUBLISHED", is_active=True)
        db.add(old)
        db.flush()
        db.add(InactiveBankCustomer(reference_version_id=old.id, customer_id="OLD-1", first_name="Legacy", last_name="Match", address_std="1 OLD ST", zip5="10001", match_key="LEGACY|MATCH|1 OLD ST|10001", is_active=True))
        db.commit()
        assert "INACTIVE_BANK_CUSTOMERS" not in pinned_reference_versions(db, "LIFE")
        record = {"first_name": "Legacy", "last_name": "Match", "address_1": "1 OLD ST", "zip": "10001"}
        assert find_suppression_reasons(db, record, product_code="LIFE", reference_version_ids=pinned_reference_versions(db, "LIFE")) == []
        assert find_suppression_reasons(db, record, product_code="LIFE", reference_version_ids={"INACTIVE_BANK_CUSTOMERS": old.id}) == ["SUPP_INACTIVE_BANK_CUSTOMER"]
    finally:
        db.close()
        engine.dispose()
