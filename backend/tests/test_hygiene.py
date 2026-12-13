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
        {"first_name": "dr", "last_name": "o'neil jr", "address_1": "45 west oak avenue suite 7"},
        {"prefixes": {"DR": "Dr."}, "suffixes": {"JR": "Jr."}, "directionals": {"WEST": "W"}, "street_abbreviations": {"AVENUE": "AVE"}, "unit_designators": {"SUITE": "STE"}},
    )
    assert result.standardized_record["first_name"] == "Dr."
    assert result.standardized_record["last_name"] == "O'neil Jr."
    assert result.standardized_record["address_1"] == "45 W OAK AVE"
    assert result.standardized_record["address_2"] == "STE 7"


def test_batch_hygiene_does_not_drop_records() -> None:
    results = standardize_records([{"first_name": "ava"}, {"first_name": " li "}], {})
    assert len(results) == 2
    assert [item.standardized_record["first_name"] for item in results] == ["Ava", "Li"]


def test_full_state_name_is_standardized_to_postal_code() -> None:
    result = standardize_record({"state": " teXAS "}, {})
    assert result.standardized_record["state"] == "TX"
    assert result.original_record["state"] == " teXAS "


def test_common_address_cleanup_requires_no_ruleset_mappings() -> None:
    result = standardize_record(
        {"first_name": "  dR  ", "last_name": " SMITH jr ", "full_address": " 123 north main street apartment 4b ", "city": "  aUsTin ", "state": "teXAS"},
        {},
    )
    assert result.standardized_record["first_name"] == "Dr."
    assert result.standardized_record["last_name"] == "Smith Jr."
    assert result.standardized_record["address_1"] == "123 N MAIN ST"
    assert result.standardized_record["address_2"] == "APT 4B"
    assert result.standardized_record["city"] == "Austin"
    assert result.standardized_record["state"] == "TX"


def test_partner_mapping_can_override_built_in_hygiene() -> None:
    result = standardize_record({"address_1": "10 street"}, {"street_abbreviations": {"street": "STR"}})
    assert result.standardized_record["address_1"] == "10 STR"


def test_unit_designator_does_not_split_street_name_prefix() -> None:
    result = standardize_record({"address_1": "5032 N Stewart Street"}, {})
    assert result.standardized_record["address_1"] == "5032 N STEWART ST"
    assert "address_2" not in result.standardized_record


def test_apartment_number_shorthand_is_split_without_configuration() -> None:
    result = standardize_record({"address_1": "12 River Road #4B"}, {})
    assert result.standardized_record["address_1"] == "12 RIVER RD"
    assert result.standardized_record["address_2"] == "APT 4B"


def test_parsed_street_name_is_preserved_and_unit_is_separated():
    result = standardize_record({"address_1": "125 Street Road, Apartment 4B"}, {}).standardized_record
    assert result["address_1"] == "125 STREET RD"
    assert result["address_2"] == "APT 4B"
    assert standardize_record({"address_1": "125 Mian Street"}, {}).standardized_record["address_1"] == "125 MIAN ST"
