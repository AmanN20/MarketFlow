"""Sandbox replay must read the same decrypted raw bytes as production intake."""

from app.api.v1.sandbox import (
    SandboxTolerance,
    _read_input,
    _pinned_reference_ids,
    _reference_version_by_saved_id,
    _tolerance_results,
)
from app.db.models import ReferenceVersion
from app.db.session import SessionLocal
from app.services.storage import storage_client


def test_sandbox_reads_decrypted_historical_csv(monkeypatch) -> None:
    monkeypatch.setattr(
        storage_client,
        "get_bytes",
        lambda _: b"first_name,last_name,zip\nOlivia,Bennett,47763\nMarcus,Reed,43215\n",
    )
    monkeypatch.setattr(
        storage_client,
        "resolve_local_path",
        lambda _: (_ for _ in ()).throw(AssertionError("Encrypted storage must not be parsed directly")),
    )

    frame = _read_input("raw/partner/file.csv", "file.csv")

    assert frame.height == 2
    assert frame.columns == ["first_name", "last_name", "zip"]


def test_sandbox_cass_tolerance_uses_cass_rejection_rate() -> None:
    counts = {
        "total_records": 16,
        "valid_records": 12,
        "rejected_records": 4,
        "cass_rejected_records": 12,
        "cass_passed_records": 0,
        "duplicate_records": 0,
        "suppressed_records": 0,
    }
    result = _tolerance_results(
        counts,
        [SandboxTolerance(step_name="CASS", warn_threshold_pct=5, stop_threshold_pct=8)],
    )[0]

    assert result["observed_pct"] == 100
    assert result["status"] == "STOP"


def test_sandbox_resolves_saved_reference_id_as_string() -> None:
    db = SessionLocal()
    try:
        reference = db.query(ReferenceVersion).order_by(ReferenceVersion.id).first()
        assert reference is not None
        resolved = _reference_version_by_saved_id(db, str(reference.id))
        assert resolved is not None
        assert resolved.id == reference.id
    finally:
        db.close()


def test_sandbox_resolves_named_and_product_scoped_postal_reference_pins() -> None:
    pinned = {
        "CASS:GLOBAL:LIST:BASELINE": "11",
        "CASS:TERM_LIFE_1:LIST:CAMPAIGN": "12",
        "NCOA:GLOBAL:LIST:BASELINE": "21",
    }

    assert _pinned_reference_ids(pinned, "CASS", "TERM_LIFE_1") == ["12", "11"]
    assert _pinned_reference_ids(pinned, "NCOA", "TERM_LIFE_1") == ["21"]
