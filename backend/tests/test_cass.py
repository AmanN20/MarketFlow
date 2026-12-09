import polars as pl

from app.services.cass import process_cass_record, process_cass_records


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


def test_cass_unmatched_record_receives_configured_default_status() -> None:
    result = process_cass_record({"address_1": "999 UNKNOWN RD", "city": "NOWHERE", "state": "IL", "zip": "00000"}, _reference(), reference_version_id=7, default_dpv_status="NOT_DELIVERABLE")
    assert result.matched is False
    assert result.dpv_status == "NOT_DELIVERABLE"
    assert result.reason_code == "CASS_UNDELIVERABLE"


def test_cass_batch_reuses_reference_and_preserves_row_count() -> None:
    results = process_cass_records([{"address_1": "123 N MAIN ST", "city": "SPRINGFIELD", "state": "IL", "zip": "62701"}, {"address_1": "999 UNKNOWN RD", "city": "NOWHERE", "state": "IL", "zip": "00000"}], _reference(), reference_version_id=7)
    assert len(results) == 2
    assert [item.matched for item in results] == [True, False]
