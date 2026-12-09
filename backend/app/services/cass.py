"""Simulated CASS/DPV processing backed by project reference data."""

from __future__ import annotations

from dataclasses import dataclass
import io
from typing import Mapping

import polars as pl
from sqlalchemy.orm import Session

from app.db.models import ReferenceVersion
from app.services.storage import storage_client


@dataclass(frozen=True)
class CassResult:
    original_record: dict
    processed_record: dict
    matched: bool
    changed: bool
    dpv_status: str
    reason_code: str | None
    reference_version_id: int


def _normalise(value: object) -> str:
    return " ".join(str(value or "").upper().strip().split())


def _zip5(value: object) -> str:
    return "".join(character for character in str(value or "") if character.isdigit())[:5]


def _record_key(record: Mapping[str, object]) -> tuple[str, str, str, str]:
    address = record.get("address_std") or record.get("address_1")
    city = record.get("city_std") or record.get("city")
    state = record.get("state")
    zip_value = record.get("zip5") or record.get("zip") or record.get("zip_code")
    return _normalise(address), _normalise(city), _normalise(state), _zip5(zip_value)


def _reference_index(reference: pl.DataFrame) -> dict[tuple[str, str, str, str], dict]:
    required = {"address_std", "city_std", "state", "zip5", "zip4", "dpv_status"}
    missing = required - set(reference.columns)
    if missing:
        raise ValueError(f"CASS reference is missing required columns: {', '.join(sorted(missing))}")
    return {
        (_normalise(row["address_std"]), _normalise(row["city_std"]), _normalise(row["state"]), _zip5(row["zip5"])): row
        for row in reference.to_dicts()
    }


def process_cass_record(
    record: Mapping[str, object],
    reference: pl.DataFrame,
    *,
    reference_version_id: int,
    default_dpv_status: str = "NOT_DELIVERABLE",
) -> CassResult:
    """Match one standardized record against the simulated CASS table."""
    original = dict(record)
    processed = dict(record)
    matched_row = _reference_index(reference).get(_record_key(record))
    if matched_row is None:
        processed["dpv_status"] = default_dpv_status
        return CassResult(original, processed, False, processed != original, default_dpv_status, "CASS_UNDELIVERABLE", reference_version_id)

    zip5 = _zip5(matched_row["zip5"])
    zip4 = _zip5(matched_row["zip4"])
    if zip4:
        combined_zip = f"{zip5}-{zip4}"
        if "zip" in processed:
            processed["zip"] = combined_zip
        elif "zip_code" in processed:
            processed["zip_code"] = combined_zip
        else:
            processed["zip"] = combined_zip
    processed["zip5"] = zip5
    processed["zip4"] = zip4 or None
    dpv_status = str(matched_row["dpv_status"] or default_dpv_status).upper()
    processed["dpv_status"] = dpv_status
    reason_code = "CASS_MISSING_UNIT" if dpv_status == "MISSING_UNIT" else None
    return CassResult(original, processed, True, processed != original, dpv_status, reason_code, reference_version_id)


def process_cass_records(
    records: list[Mapping[str, object]],
    reference: pl.DataFrame,
    *,
    reference_version_id: int,
    default_dpv_status: str = "NOT_DELIVERABLE",
) -> list[CassResult]:
    index = _reference_index(reference)
    # Reuse one validated index across the batch rather than rebuilding it per row.
    return [_process_with_index(record, index, reference_version_id, default_dpv_status) for record in records]


def _process_with_index(record: Mapping[str, object], index: dict[tuple[str, str, str, str], dict], version_id: int, default_status: str) -> CassResult:
    original = dict(record)
    processed = dict(record)
    matched_row = index.get(_record_key(record))
    if matched_row is None:
        processed["dpv_status"] = default_status
        return CassResult(original, processed, False, processed != original, default_status, "CASS_UNDELIVERABLE", version_id)
    zip5 = _zip5(matched_row["zip5"])
    zip4 = _zip5(matched_row["zip4"])
    combined_zip = f"{zip5}-{zip4}" if zip4 else zip5
    if "zip" in processed:
        processed["zip"] = combined_zip
    elif "zip_code" in processed:
        processed["zip_code"] = combined_zip
    else:
        processed["zip"] = combined_zip
    processed["zip5"] = zip5
    processed["zip4"] = zip4 or None
    dpv_status = str(matched_row["dpv_status"] or default_status).upper()
    processed["dpv_status"] = dpv_status
    reason_code = "CASS_MISSING_UNIT" if dpv_status == "MISSING_UNIT" else None
    return CassResult(original, processed, True, processed != original, dpv_status, reason_code, version_id)


def load_active_cass_reference(db: Session) -> tuple[int, pl.DataFrame]:
    """Load the currently published simulated CASS reference and its version."""
    version = db.query(ReferenceVersion).filter(ReferenceVersion.ref_type == "CASS", ReferenceVersion.status == "PUBLISHED", ReferenceVersion.is_active.is_(True)).order_by(ReferenceVersion.version_number.desc()).first()
    if not version:
        raise ValueError("No published CASS reference version is available")
    data = storage_client.get_bytes(version.storage_uri)
    if version.storage_uri.lower().endswith(".parquet"):
        reference = pl.read_parquet(io.BytesIO(data))
    else:
        reference = pl.read_csv(io.BytesIO(data), infer_schema_length=100)
    _reference_index(reference)
    return version.id, reference
