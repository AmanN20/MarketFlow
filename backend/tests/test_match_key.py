import pytest

from app.services.match_key import generate_match_key, generate_match_keys


def test_match_key_uses_configured_fields_and_is_deterministic() -> None:
    config = {"fields": ["last_name", "address_1", "zip5"], "level": "INDIVIDUAL"}
    first = generate_match_key({"last_name": " Smith ", "address_1": "123 Main St", "zip": "60601"}, config)
    second = generate_match_key({"last_name": "SMITH", "address_1": " 123 Main St ", "zip5": "60601"}, config)
    assert first.match_key == second.match_key
    assert first.processed_record["match_key"] == first.match_key
    assert first.fields == ("last_name", "address_1", "zip5")


def test_different_configured_field_values_produce_different_keys() -> None:
    config = {"fields": ["last_name", "address_1", "zip5"]}
    first = generate_match_key({"last_name": "Smith", "address_1": "123 Main St", "zip": "60601"}, config)
    second = generate_match_key({"last_name": "Smith", "address_1": "456 Main St", "zip": "60601"}, config)
    assert first.match_key != second.match_key


def test_batch_key_generation_preserves_record_count() -> None:
    results = generate_match_keys([{"last_name": "Smith"}, {"last_name": "Jones"}], {"fields": ["last_name"]})
    assert len(results) == 2
    assert all(len(result.match_key) == 64 for result in results)


def test_missing_match_key_configuration_is_rejected() -> None:
    with pytest.raises(ValueError, match="fields list"):
        generate_match_key({"last_name": "Smith"}, {})


def test_match_key_result_contains_lineage_safe_key_and_canonical_inputs() -> None:
    result = generate_match_key({"last_name": "Smith", "address_1": "123 Main St", "zip": "60601"}, {"fields": ["last_name", "address_1", "zip5"]})
    assert result.canonical_value == "SMITH|123 MAIN ST|60601"
    assert result.processed_record["match_key"] == result.match_key
