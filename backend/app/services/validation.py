"""Config-driven record validation for the pipeline validation station."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import re
from typing import Mapping

from sqlalchemy.orm import Session

from app.db.models import ProspectRecord, RecordLineage
from app.services.state_codes import normalize_state


DEFAULT_REQUIRED_FIELDS = ("first_name", "last_name", "address_1", "city", "state", "zip")
DEFAULT_STATE_CODES = frozenset(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split()
)
ZIP_PATTERN = re.compile(r"^\d{5}(?:-?\d{4})?$")


@dataclass(frozen=True)
class ValidationResult:
    status: str
    reason_codes: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return self.status == "PASSED"


def validation_storage_payload(record: Mapping[str, object], result: ValidationResult) -> dict:
    """Return the persistence fields needed by record and lineage writers."""
    return {
        "status": result.status,
        "final_step": "VALIDATION",
        "reason_code": result.reason_codes[0] if result.reason_codes else None,
        "reason_codes_json": list(result.reason_codes),
        "after_snapshot_json": {"status": result.status, "reason_codes": list(result.reason_codes)},
    }


def persist_validation_result(
    db: Session,
    *,
    run_id: str,
    partner_id: int,
    raw_row_num: int,
    record: Mapping[str, object],
    result: ValidationResult,
) -> ProspectRecord:
    """Persist a validation outcome and its reason-code lineage entry."""
    payload = validation_storage_payload(record, result)
    prospect = ProspectRecord(
        run_id=run_id,
        partner_id=partner_id,
        raw_row_num=raw_row_num,
        status=payload["status"],
        final_step=payload["final_step"],
        reason_code=payload["reason_code"],
        reason_codes_json=payload["reason_codes_json"],
        first_name=_text(record.get("first_name")) or None,
        last_name=_text(record.get("last_name")) or None,
        address_1=_text(record.get("address_1")) or None,
        address_2=_text(record.get("address_2")) or None,
        city=_text(record.get("city")) or None,
        state=_text(record.get("state")) or None,
        zip_code=_text(record.get("zip")) or None,
        dob=_text(record.get("dob")) or None,
        last_mailed_date=_text(record.get("last_mailed_date")) or None,
    )
    db.add(prospect)
    db.flush()
    db.add(
        RecordLineage(
            record_id=prospect.id,
            run_id=run_id,
            step_name="VALIDATION",
            status=result.status,
            reason_code=payload["reason_code"],
            reason_codes_json=payload["reason_codes_json"],
            before_snapshot_json={"raw_row_num": raw_row_num},
            after_snapshot_json=payload["after_snapshot_json"],
        )
    )
    return prospect


def _text(value: object) -> str:
    return str(value).strip() if value is not None else ""


def _parse_date(value: object) -> date | None:
    text = _text(value)
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _age_on(birth_date: date, today: date) -> int:
    return today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))


def validate_record(record: Mapping[str, object], rules: Mapping[str, object], *, today: date | None = None) -> ValidationResult:
    """Validate one standard-layout record using a ruleset JSON object.

    The function does not mutate the input. A pipeline station can persist the
    returned status and reason codes in its record and lineage tables.
    """
    configured_required = rules.get("required_fields")
    required_fields = tuple(configured_required) if configured_required else DEFAULT_REQUIRED_FIELDS
    junk_values = {_text(value).upper() for value in rules.get("junk_values", [])}
    state_codes = {str(value).upper() for value in rules.get("valid_state_codes", DEFAULT_STATE_CODES)}
    reason_codes: list[str] = []

    for field in required_fields:
        value = _text(record.get(field))
        if not value:
            reason_codes.append("VAL_MISSING_FIELD")
        elif value.upper() in junk_values:
            reason_codes.append("VAL_JUNK_VALUE")

    zip_value = _text(record.get("zip"))
    if zip_value and not ZIP_PATTERN.fullmatch(zip_value):
        reason_codes.append("VAL_INVALID_ZIP")

    state_value = normalize_state(record.get("state"))
    if state_value and state_value not in state_codes:
        reason_codes.append("VAL_INVALID_STATE")

    dob_value = _text(record.get("dob"))
    if dob_value:
        birth_date = _parse_date(dob_value)
        if birth_date is None:
            reason_codes.append("VAL_INVALID_DOB")
        else:
            evaluation_date = today or date.today()
            if birth_date > evaluation_date:
                reason_codes.append("VAL_FUTURE_DOB")
            else:
                age = _age_on(birth_date, evaluation_date)
                min_age = rules.get("min_age")
                max_age = rules.get("max_age")
                if (min_age is not None and age < int(min_age)) or (max_age is not None and age > int(max_age)):
                    reason_codes.append("VAL_AGE_OUT_OF_RANGE")

    unique_codes = tuple(dict.fromkeys(reason_codes))
    return ValidationResult(status="FAILED_VALIDATION" if unique_codes else "PASSED", reason_codes=unique_codes)


def validate_records(records: list[Mapping[str, object]], rules: Mapping[str, object], *, today: date | None = None) -> list[ValidationResult]:
    """Validate a batch without stopping when individual records fail."""
    return [validate_record(record, rules, today=today) for record in records]
