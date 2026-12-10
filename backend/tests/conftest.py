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

    from app.db.seed import init_db, seed_initial_data
    from app.db.session import SessionLocal

    init_db()
    db = SessionLocal()
    try:
        seed_initial_data(db)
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
