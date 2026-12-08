from fastapi import HTTPException
import pytest

from app.core.security import (
    enforce_partner_scope,
    hash_password,
    mask_pii_record,
    verify_password,
)
from app.db.models import User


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
