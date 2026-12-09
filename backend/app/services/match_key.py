"""Deterministic, configuration-driven match-key generation."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from typing import Mapping

from sqlalchemy.orm import Session

from app.db.models import ProspectRecord, RecordLineage


@dataclass(frozen=True)
class MatchKeyResult:
    original_record: dict
    processed_record: dict
    canonical_value: str
    match_key: str
    fields: tuple[str, ...]


def persist_match_key(db: Session, *, record_id: str, run_id: str, result: MatchKeyResult) -> ProspectRecord:
    """Store a generated key on a record and append a lineage event."""
    prospect = db.query(ProspectRecord).filter(ProspectRecord.id == record_id, ProspectRecord.run_id == run_id).first()
    if prospect is None:
        raise ValueError("Prospect record was not found for match-key persistence")
    prospect.match_key = result.match_key
    db.add(
        RecordLineage(
            record_id=prospect.id,
            run_id=run_id,
            step_name="MATCH_KEY",
            status="PASSED",
            match_key=result.match_key,
            before_snapshot_json={"fields": list(result.fields)},
            after_snapshot_json={"match_key": result.match_key},
        )
    )
    return prospect


def _normalise(value: object) -> str:
    return " ".join(str(value or "").upper().strip().split())


def _field_value(record: Mapping[str, object], field: str) -> object:
    if field == "zip5":
        return record.get("zip5") or record.get("zip") or record.get("zip_code")
    return record.get(field)


def generate_match_key(record: Mapping[str, object], config: Mapping[str, object]) -> MatchKeyResult:
    """Generate a stable SHA-256 key from the configured standardized fields."""
    configured_fields = config.get("fields")
    if not configured_fields or not isinstance(configured_fields, list):
        raise ValueError("Match-key configuration must provide a non-empty fields list")
    fields = tuple(str(field) for field in configured_fields)
    separator = str(config.get("separator", "|"))
    canonical = separator.join(_normalise(_field_value(record, field)) for field in fields)
    match_key = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    processed = dict(record)
    processed["match_key"] = match_key
    return MatchKeyResult(dict(record), processed, canonical, match_key, fields)


def generate_match_keys(records: list[Mapping[str, object]], config: Mapping[str, object]) -> list[MatchKeyResult]:
    return [generate_match_key(record, config) for record in records]
