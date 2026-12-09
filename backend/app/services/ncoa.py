"""Simulated NCOA mover processing backed by project reference data."""

from __future__ import annotations

from dataclasses import dataclass
import io
from typing import Mapping

import polars as pl
from sqlalchemy.orm import Session

from app.db.models import ReferenceVersion
from app.services.storage import storage_client


@dataclass(frozen=True)
class NcoaResult:
    original_record: dict
    processed_record: dict
    matched: bool
    changed: bool
    reason_code: str | None
    reference_version_id: int


def _normalise(value: object) -> str:
    return " ".join(str(value or "").upper().strip().split())


def _zip5(value: object) -> str:
    return "".join(character for character in str(value or "") if character.isdigit())[:5]


def _record_key(record: Mapping[str, object]) -> tuple[str, str, str]:
    return (
        _normalise(record.get("last_name_std") or record.get("last_name")),
        _normalise(record.get("address_std") or record.get("address_1")),
        _zip5(record.get("zip5") or record.get("zip") or record.get("zip_code")),
    )


def _reference_index(reference: pl.DataFrame) -> dict[tuple[str, str, str], dict]:
    required = {"last_name_std", "old_address_std", "old_zip5", "new_address_std", "new_city_std", "new_state", "new_zip5", "new_zip4", "move_date"}
    missing = required - set(reference.columns)
    if missing:
        raise ValueError(f"NCOA reference is missing required columns: {', '.join(sorted(missing))}")
    return {
        (_normalise(row["last_name_std"]), _normalise(row["old_address_std"]), _zip5(row["old_zip5"])): row
        for row in reference.to_dicts()
    }


def process_ncoa_record(record: Mapping[str, object], reference: pl.DataFrame, *, reference_version_id: int) -> NcoaResult:
    """Match one standardized record against the simulated movers table."""
    return _process_with_index(record, _reference_index(reference), reference_version_id)


def process_ncoa_records(records: list[Mapping[str, object]], reference: pl.DataFrame, *, reference_version_id: int) -> list[NcoaResult]:
    index = _reference_index(reference)
    return [_process_with_index(record, index, reference_version_id) for record in records]


def _process_with_index(record: Mapping[str, object], index: dict[tuple[str, str, str], dict], version_id: int) -> NcoaResult:
    original = dict(record)
    processed = dict(record)
    mover = index.get(_record_key(record))
    if mover is None:
        processed["ncoa_moved"] = False
        processed["ncoa_reference_version_id"] = version_id
        return NcoaResult(original, processed, False, False, None, version_id)

    processed["old_address_1"] = record.get("address_1")
    processed["old_city"] = record.get("city")
    processed["old_state"] = record.get("state")
    processed["old_zip"] = record.get("zip") or record.get("zip_code")
    processed["address_1"] = mover["new_address_std"]
    processed["city"] = mover["new_city_std"]
    processed["state"] = mover["new_state"]
    new_zip5 = _zip5(mover["new_zip5"])
    new_zip4 = _zip5(mover["new_zip4"])
    processed["zip"] = f"{new_zip5}-{new_zip4}" if new_zip4 else new_zip5
    processed["ncoa_new_zip5"] = new_zip5
    processed["ncoa_new_zip4"] = new_zip4 or None
    processed["ncoa_move_date"] = mover["move_date"]
    processed["ncoa_moved"] = True
    processed["ncoa_reference_version_id"] = version_id
    return NcoaResult(original, processed, True, True, "NCOA_MOVED", version_id)


def load_active_ncoa_reference(db: Session) -> tuple[int, pl.DataFrame]:
    """Load the currently published simulated NCOA reference and its version."""
    version = db.query(ReferenceVersion).filter(ReferenceVersion.ref_type == "NCOA", ReferenceVersion.status == "PUBLISHED", ReferenceVersion.is_active.is_(True)).order_by(ReferenceVersion.version_number.desc()).first()
    if not version:
        raise ValueError("No published NCOA reference version is available")
    data = storage_client.get_bytes(version.storage_uri)
    reference = pl.read_parquet(io.BytesIO(data)) if version.storage_uri.lower().endswith(".parquet") else pl.read_csv(io.BytesIO(data), infer_schema_length=100)
    _reference_index(reference)
    return version.id, reference
