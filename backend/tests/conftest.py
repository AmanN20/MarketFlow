"""Keep integration tests and their published configuration out of the dev database."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


source_database_url = os.environ.get("DATABASE_URL")
if not source_database_url:
    raise RuntimeError("Set DATABASE_URL before running the backend tests")

source_url = make_url(source_database_url)
if source_url.get_backend_name() != "postgresql":
    raise RuntimeError("Backend integration tests require PostgreSQL")

test_database_name = f"marketflow_pytest_{uuid4().hex[:12]}"
test_url = source_url.set(database=test_database_name)
test_storage_path = Path(tempfile.mkdtemp(prefix="marketflow-pytest-"))
os.environ["DATABASE_URL"] = test_url.render_as_string(hide_password=False)
os.environ["LOCAL_STORAGE_PATH"] = str(test_storage_path)
os.environ["ENVIRONMENT"] = "test"

admin_engine = create_engine(source_url.set(database="postgres"), isolation_level="AUTOCOMMIT")


def pytest_sessionstart(session: pytest.Session) -> None:
    with admin_engine.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{test_database_name}"'))

    from app.db.seed import init_db, seed_initial_data, seed_synthetic_acxiom_data
    from app.db.session import SessionLocal
    from app.db.models import Partner, Policyholder, PriorResponder, ReferenceVersion, User, UserPartnerAccess
    from app.services.storage import storage_client

    init_db()
    db = SessionLocal()
    try:
        seed_initial_data(db)
        # Integration tests use scoped Operations accounts. Give the seeded
        # Operations user access to the seeded partner fixtures only.
        operations = db.query(User).filter_by(email="ops@marketflow.local").one_or_none()
        if operations:
            operations.partner_accesses.clear()
            operations.partner_id = None
            for partner in db.query(Partner).all():
                operations.partner_accesses.append(UserPartnerAccess(partner_id=partner.id))
        seed_synthetic_acxiom_data(db)

        # Pin realistic postal reference fixtures so run-level integration
        # tests exercise the same CASS/NCOA readers used in production.
        demo_data = Path(__file__).parents[1] / "app" / "db" / "demo_data"
        for ref_type, filename in (("CASS", "cass_axis_expanded.csv"), ("NCOA", "ncoa_axis_expanded.csv")):
            if db.query(ReferenceVersion).filter_by(ref_type=ref_type, status="PUBLISHED", is_active=True).first():
                continue
            content = (demo_data / filename).read_bytes()
            version = ReferenceVersion(
                ref_type=ref_type, version_number=1,
                storage_uri=storage_client.put_bytes(f"tests/reference/{filename}", content),
                checksum_sha256=storage_client.sha256_bytes(content),
                record_count=max(len(content.decode("utf-8").splitlines()) - 1, 0),
                original_file_name=filename, status="PUBLISHED", is_active=True,
                validation_errors_json=[],
            )
            db.add(version)

        # The pipeline integration tests need approved policyholder and prior
        # responder sources in addition to the deceased/Do Not Mail fixtures.
        for ref_type, model, rows in (
            ("POLICYHOLDERS", Policyholder, [("Fixture", "Member", "1 TEST WAY", "60601")]),
            ("PRIOR_RESPONDERS", PriorResponder, [("Fixture", "Responder", "2 TEST WAY", "60601")]),
        ):
            if db.query(ReferenceVersion).filter_by(ref_type=ref_type, status="PUBLISHED", is_active=True).first():
                continue
            content = ("first_name,last_name,address_std,zip5\n" + "".join(
                f"{first},{last},{address},{zip5}\n" for first, last, address, zip5 in rows
            )).encode()
            version = ReferenceVersion(
                ref_type=ref_type, product_code=None, dataset_name="GLOBAL", version_number=1,
                storage_uri=storage_client.put_bytes(f"tests/{ref_type.lower()}/v1.csv", content),
                checksum_sha256=storage_client.sha256_bytes(content), record_count=len(rows),
                original_file_name=f"{ref_type.lower()}-fixture.csv", status="PUBLISHED", is_active=True,
                validation_errors_json=[],
            )
            db.add(version)
            db.flush()
            for first, last, address, zip5 in rows:
                values = dict(reference_version_id=version.id, first_name=first, last_name=last,
                              address_std=address, zip5=zip5,
                              match_key=f"{first.upper()}|{last.upper()}|{address}|{zip5}", is_active=True)
                if model is Policyholder:
                    db.add(model(**values, policy_number="FIXTURE-1"))
                else:
                    db.add(model(**values, response_date="2026-01-01"))
        db.commit()
    finally:
        db.close()


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    from app.db.session import engine

    engine.dispose()
    if test_database_name.startswith("marketflow_pytest_"):
        with admin_engine.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{test_database_name}" WITH (FORCE)'))
    admin_engine.dispose()
    shutil.rmtree(test_storage_path)


@pytest.fixture(autouse=True)
def prevent_background_pipeline_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests inspect queued runs without dispatching them to the dev worker."""
    from app.worker.celery_app import process_pipeline

    monkeypatch.setattr(process_pipeline, "delay", lambda *args, **kwargs: None)
