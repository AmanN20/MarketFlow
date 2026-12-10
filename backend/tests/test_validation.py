from datetime import date

from app.services.validation import validate_record, validate_records, validation_storage_payload


def test_valid_record_passes_with_configured_rules() -> None:
    result = validate_record(
        {"first_name": "Ava", "last_name": "Stone", "address_1": "1 Main St", "city": "Chicago", "state": "IL", "zip": "60601", "dob": "1985-05-20"},
        {"required_fields": ["first_name", "last_name", "address_1", "city", "state", "zip"], "min_age": 18, "max_age": 95, "junk_values": ["TEST", "N/A"]},
        today=date(2026, 12, 9),
    )
    assert result.passed
    assert result.reason_codes == ()


def test_full_state_name_passes_but_unknown_state_still_fails() -> None:
    record = {"first_name": "Marcus", "last_name": "Reed", "address_1": "9085 S KIMBERLY LN", "city": "North Angela", "state": "teXAS", "zip": "73373"}
    assert validate_record(record, {}).passed
    assert validate_record({**record, "state": "Texass"}, {}).reason_codes == ("VAL_INVALID_STATE",)
    assert validate_record(record, {"valid_state_codes": ["OH"]}).reason_codes == ("VAL_INVALID_STATE",)


def test_record_returns_multiple_validation_reason_codes() -> None:
    result = validate_record(
        {"first_name": "TEST", "last_name": "", "address_1": "1 Main St", "city": "Chicago", "state": "ZZ", "zip": "123", "dob": "2030-01-01"},
        {"junk_values": ["TEST"], "min_age": 18, "max_age": 95},
        today=date(2026, 12, 9),
    )
    assert result.status == "FAILED_VALIDATION"
    assert set(result.reason_codes) == {"VAL_JUNK_VALUE", "VAL_MISSING_FIELD", "VAL_INVALID_ZIP", "VAL_INVALID_STATE", "VAL_FUTURE_DOB"}


def test_age_bounds_and_dob_formats_are_configured() -> None:
    result = validate_record(
        {"first_name": "Ava", "last_name": "Stone", "address_1": "1 Main St", "city": "Chicago", "state": "IL", "zip": "60601", "dob": "12/09/2010"},
        {"min_age": 21, "max_age": 65},
        today=date(2026, 12, 9),
    )
    assert result.reason_codes == ("VAL_AGE_OUT_OF_RANGE",)


def test_custom_state_codes_and_required_fields_are_honoured() -> None:
    result = validate_record(
        {"name": "Ava", "region": "XX", "postal": "12345-6789"},
        {"required_fields": ["name", "region", "postal"], "valid_state_codes": ["XX"]},
    )
    assert result.passed


def test_batch_validation_continues_after_failed_record() -> None:
    results = validate_records(
        [{"first_name": "Ava", "last_name": "Stone", "address_1": "1 Main St", "city": "Chicago", "state": "IL", "zip": "60601"}, {"first_name": "", "last_name": "Stone", "address_1": "1 Main St", "city": "Chicago", "state": "IL", "zip": "60601"}],
        {},
    )
    assert [result.status for result in results] == ["PASSED", "FAILED_VALIDATION"]


def test_storage_payload_preserves_all_reason_codes_for_lineage() -> None:
    result = validate_record(
        {"first_name": "TEST", "last_name": "", "address_1": "1 Main St", "city": "Chicago", "state": "ZZ", "zip": "123"},
        {"junk_values": ["TEST"]},
    )
    payload = validation_storage_payload({}, result)
    assert payload["status"] == "FAILED_VALIDATION"
    assert payload["reason_code"] == "VAL_JUNK_VALUE"
    assert payload["reason_codes_json"] == ["VAL_JUNK_VALUE", "VAL_MISSING_FIELD", "VAL_INVALID_ZIP", "VAL_INVALID_STATE"]
    assert payload["after_snapshot_json"]["reason_codes"] == payload["reason_codes_json"]
