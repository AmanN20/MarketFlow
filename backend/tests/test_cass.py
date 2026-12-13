import polars as pl
from pathlib import Path

from app.services.cass import process_cass_record, process_cass_records
from app.services.hygiene import standardize_record
from app.services.validation import validate_record
from app.db.models import RulesetVersion
from app.db.session import SessionLocal


def _reference() -> pl.DataFrame:
    return pl.DataFrame({
        "address_std": ["123 N MAIN ST", "500 OAK AVE"],
        "city_std": ["SPRINGFIELD", "CHICAGO"],
        "state": ["IL", "IL"],
        "zip5": ["62701", "60601"],
        "zip4": ["1234", ""],
        "dpv_status": ["CONFIRMED", "MISSING_UNIT"],
        "lacs_converted": [False, False],
    })


def test_cass_match_appends_zip4_and_preserves_original() -> None:
    record = {"address_1": "123 N MAIN ST", "city": "SPRINGFIELD", "state": "IL", "zip": "62701"}
    result = process_cass_record(record, _reference(), reference_version_id=7)
    assert result.matched is True
    assert result.processed_record["zip"] == "62701-1234"
    assert result.processed_record["dpv_status"] == "CONFIRMED"
    assert result.original_record == record
    assert result.reference_version_id == 7


def test_cass_missing_unit_is_tracked_without_rejecting_the_record() -> None:
    result = process_cass_record({"address_1": "500 OAK AVE", "city": "CHICAGO", "state": "IL", "zip": "60601"}, _reference(), reference_version_id=7)
    assert result.dpv_status == "MISSING_UNIT"
    assert result.reason_code == "CASS_MISSING_UNIT"
    assert result.matched is True


def test_cass_unmatched_record_is_unverified() -> None:
    result = process_cass_record({"address_1": "999 UNKNOWN RD", "city": "NOWHERE", "state": "IL", "zip": "00000"}, _reference(), reference_version_id=7)
    assert result.matched is False
    assert result.dpv_status == "UNVERIFIED"
    assert result.reason_code == "CASS_UNVERIFIED"


def test_cass_batch_reuses_reference_and_preserves_row_count() -> None:
    results = process_cass_records([{"address_1": "123 N MAIN ST", "city": "SPRINGFIELD", "state": "IL", "zip": "62701"}, {"address_1": "999 UNKNOWN RD", "city": "NOWHERE", "state": "IL", "zip": "00000"}], _reference(), reference_version_id=7)
    assert len(results) == 2
    assert [item.matched for item in results] == [True, False]


def test_mixed_case_full_state_name_reaches_cass_as_postal_code() -> None:
    record = {"first_name": "Marcus", "last_name": "Reed", "address_1": "9085 S KIMBERLY LN", "city": "North Angela", "state": "teXAS", "zip": "73373"}
    reference = pl.DataFrame({"address_std": ["9085 S KIMBERLY LN"], "city_std": ["NORTH ANGELA"], "state": ["TX"], "zip5": ["73373"], "zip4": ["2002"], "dpv_status": ["DELIVERABLE"]})

    assert validate_record(record, {}).passed
    standardized = standardize_record(record, {}).standardized_record
    assert standardized["state"] == "TX"
    cass = process_cass_record(standardized, reference, reference_version_id=1)
    assert cass.matched
    assert cass.processed_record["zip"] == "73373-2002"


def test_demo_reference_matches_axis_addresses_after_hygiene() -> None:
    db = SessionLocal()
    try:
        ruleset = db.query(RulesetVersion).filter_by(version_number=1).one()
        reference_path = Path(__file__).resolve().parents[1] / "app" / "db" / "demo_data" / "cass_axis_expanded.csv"
        reference = pl.read_csv(reference_path, infer_schema_length=100)
        records = [
            {"address_1": "8861 S DANIEL AVE", "city": "New Jacobport", "state": "OH", "zip": "79828"},
            {"address_1": "9085 S KIMBERLY LN", "city": "North Angela", "state": "MN", "zip": "73373"},
            {"address_1": "8164 N BAKER ST", "city": "Christinefort", "state": "IN", "zip": "20459"},
            {"address_1": "6215 W RAY AVE", "city": "Elizabethtown", "state": "CO", "zip": "83580"},
            {"address_1": "5032 N STEWART ST", "city": "Port David", "state": "GA", "zip": "44688"},
            {"address_1": "7544 N MARK DR", "city": "Owensland", "state": "IN", "zip": "91352"},
            {"address_1": "7249 S HOFFMAN LN", "city": "Andradestad", "state": "FL", "zip": "47763"},
            {"address_1": "245 Oak Avenue", "city": "Columbus", "state": "OH", "zip": "43215"},
            {"address_1": "910 Cedar Boulevard", "city": "Detroit", "state": "MI", "zip": "48201"},
            {"address_1": "33 Birch Lane", "city": "Milwaukee", "state": "WI", "zip": "53202"},
        ]
        standardized = [
            standardize_record(record, ruleset.hygiene_rules_json).standardized_record
            for record in records
        ]
        results = process_cass_records(
            standardized, reference, reference_version_id=1
        )
        assert all(result.matched for result in results)
        assert [result.processed_record["zip"] for result in results] == [
            "79828-1001", "73373-1002", "20459-1003", "83580-1004", "44688-1005",
            "91352-1006", "47763-1007", "43215-1008", "48201-1009", "53202-1010",
        ]
    finally:
        db.close()


def test_expanded_axis_demo_reference_covers_current_state_variants() -> None:
    reference_path = Path(__file__).resolve().parents[1] / "app" / "db" / "demo_data" / "cass_axis_expanded.csv"
    reference = pl.read_csv(reference_path, infer_schema_length=100)
    records = [
        ("8861 S DANIEL AVE", "New Jacobport", "OH", "79828"),
        ("9085 S KIMBERLY LN", "North Angela", "TX", "73373"),
        ("8164 N BAKER ST", "Christinefort", "IN", "20459"),
        ("6215 W RAY AVE", "Elizabethtown", "TX", "83580"),
        ("5032 N STEWART ST", "Port David", "TX", "44688"),
        ("7544 N MARK DR", "Owensland", "IN", "91352"),
        ("7249 S HOFFMAN LN", "Andradestad", "FL", "47763"),
        ("245 OAK AVE", "Columbus", "TX", "43215"),
        ("245 OAK AVE", "Columbus", "FL", "43215"),
        ("77 PINE ST", "Chicago", "FL", "60614"),
        ("88 LAKE RD", "Chicago", "IL", "60615"),
        ("14 HILL RD", "Chicago", "TX", "60616"),
        ("910 CEDAR BLVD", "Detroit", "TX", "48201"),
        ("33 BIRCH LN", "Milwaukee", "TX", "53202"),
    ]
    results = process_cass_records(
        [{"address_1": address, "city": city, "state": state, "zip": zip5} for address, city, state, zip5 in records],
        reference,
        reference_version_id=1,
    )
    assert len(results) == 14
    assert all(result.matched and result.reason_code is None for result in results)
    assert all(result.processed_record["zip"].startswith(record[3] + "-") for result, record in zip(results, records))


def test_postal_reference_supplies_corrections_and_explicit_negative_results():
    reference = _reference().with_columns(pl.Series("dpv_status", ["CONFIRMED", "NOT_DELIVERABLE"]),
                                          pl.Series("corrected_address_std", ["123 MAIN ST", None]))
    corrected, negative = process_cass_records(reference.to_dicts(), reference, reference_version_id=7)
    assert corrected.processed_record["address_1"] == "123 MAIN ST"
    assert negative.reason_code == "CASS_CONFIRMED_UNDELIVERABLE"
