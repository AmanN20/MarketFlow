from app.services.hygiene import standardize_record, standardize_records


def test_standardizes_names_address_and_combined_unit() -> None:
    original = {"first_name": "  jOhN  ", "last_name": "sMITH", "address": "123 north main street apartment 4b", "city": " springfield ", "state": "il"}
    result = standardize_record(
        original,
        {
            "directionals": {"NORTH": "N"},
            "street_abbreviations": {"STREET": "ST"},
            "unit_designators": {"APARTMENT": "APT"},
            "combined_address_fields": ["address"],
        },
    )
    assert result.standardized_record["first_name"] == "John"
    assert result.standardized_record["last_name"] == "Smith"
    assert result.standardized_record["address_1"] == "123 N MAIN ST"
    assert result.standardized_record["address_2"] == "APT 4B"
    assert result.standardized_record["city"] == "Springfield"
    assert result.standardized_record["state"] == "IL"
    assert result.original_record == original
    assert "address_1" in result.changed_fields


def test_configured_prefix_suffix_and_unit_abbreviations_are_applied() -> None:
    result = standardize_record(
        {"first_name": "dr", "last_name": "o'neil jr", "address_1": "45 west avenue suite 7"},
        {"prefixes": {"DR": "Dr."}, "suffixes": {"JR": "Jr."}, "directionals": {"WEST": "W"}, "street_abbreviations": {"AVENUE": "AVE"}, "unit_designators": {"SUITE": "STE"}},
    )
    assert result.standardized_record["first_name"] == "Dr."
    assert result.standardized_record["last_name"] == "O'neil Jr."
    assert result.standardized_record["address_1"] == "45 W AVE"
    assert result.standardized_record["address_2"] == "STE 7"


def test_batch_hygiene_does_not_drop_records() -> None:
    results = standardize_records([{"first_name": "ava"}, {"first_name": " li "}], {})
    assert len(results) == 2
    assert [item.standardized_record["first_name"] for item in results] == ["Ava", "Li"]
