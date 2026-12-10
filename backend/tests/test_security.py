from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import uuid

from app.core.security import (
    enforce_partner_scope,
    hash_password,
    mask_pii_record,
    verify_password,
)
from app.db.models import User
from app.db.models import ProspectRecord
from app.db.session import Base
from app.services.encryption import decrypt_text, encrypt_text


def test_password_hashing_roundtrip() -> None:
    hashed = hash_password("Secret!123")
    assert hashed.startswith("pbkdf2_sha256$")
    assert verify_password("Secret!123", hashed) is True
    assert verify_password("Wrong!123", hashed) is False


def test_pii_masking_for_readonly_vs_admin() -> None:
    raw = {
        "first_name": "John",
        "last_name": "Smith",
        "address_1": "123 N MAIN ST",
        "dob": "1980-05-12",
        "state": "IL",
    }
    masked = mask_pii_record(raw, "READ_ONLY")
    assert masked["first_name"] == "J**n"
    assert masked["last_name"] == "S***h"
    assert masked["dob"] == "****-**-**"
    assert masked["state"] == "IL"

    unmasked = mask_pii_record(raw, "DATA_OPS")
    assert unmasked == raw


def test_partner_isolation() -> None:
    scoped_user = User(id=1, email="a@b.com", full_name="A", password_hash="x", role="ANALYST", partner_id=1)
    enforce_partner_scope(scoped_user, 1)
    with pytest.raises(HTTPException) as exc:
        enforce_partner_scope(scoped_user, 2)
    assert exc.value.status_code == 403

    global_user = User(id=2, email="admin@b.com", full_name="Admin", password_hash="x", role="ADMIN", partner_id=None)
    enforce_partner_scope(global_user, 2)


def test_customer_pii_is_encrypted_at_rest_and_decrypted_for_application() -> None:
    assert decrypt_text(encrypt_text("John Smith")) == "John Smith"
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        record = ProspectRecord(
            id=str(uuid.uuid4()), run_id="security-run", partner_id=1, raw_row_num=1,
            status="PASSED", final_step="VALIDATION", first_name="John", last_name="Smith",
            address_1="123 N MAIN ST", city="Chicago", state="IL", zip_code="60601", dob="1980-05-12",
        )
        db.add(record)
        db.commit()
        stored = db.execute(text("SELECT first_name FROM prospect_records")).scalar_one()
        assert stored.startswith("enc:v1:")
        assert db.get(ProspectRecord, record.id).first_name == "John"
    finally:
        db.close()
