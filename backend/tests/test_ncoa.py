import polars as pl
from pathlib import Path

from app.services.ncoa import process_ncoa_record, process_ncoa_records


def _reference() -> pl.DataFrame:
    return pl.DataFrame({
        "last_name_std": ["STONE", "HART"],
        "old_address_std": ["123 N MAIN ST", "500 OAK AVE"],
        "old_zip5": ["62701", "60601"],
        "new_address_std": ["200 N RILEY AVE", "201 N BRUCE AVE"],
        "new_city_std": ["MADISON", "INDIANAPOLIS"],
        "new_state": ["WI", "IN"],
        "new_zip5": ["53703", "46201"],
        "new_zip4": ["2000", "2001"],
        "move_date": ["2026-10-01", "2026-09-30"],
    })


def test_ncoa_match_preserves_old_and_stores_new_address() -> None:
    record = {"last_name": "Stone", "address_1": "123 N MAIN ST", "city": "Springfield", "state": "IL", "zip": "62701"}
    result = process_ncoa_record(record, _reference(), reference_version_id=9)
    assert result.matched is True
    assert result.changed is True
    assert result.processed_record["old_address_1"] == "123 N MAIN ST"
    assert result.processed_record["address_1"] == "200 N RILEY AVE"
    assert result.processed_record["city"] == "MADISON"
    assert result.processed_record["state"] == "WI"
    assert result.processed_record["zip"] == "53703-2000"
    assert result.processed_record["ncoa_move_date"] == "2026-10-01"
    assert result.reason_code == "NCOA_MOVED"
    assert result.reference_version_id == 9
    assert result.original_record == record


def test_ncoa_unmatched_record_is_unchanged_except_tracking_fields() -> None:
    record = {"last_name": "Unknown", "address_1": "999 UNKNOWN RD", "city": "Nowhere", "state": "IL", "zip": "00000"}
    result = process_ncoa_record(record, _reference(), reference_version_id=9)
    assert result.matched is False
    assert result.changed is False
    assert result.processed_record["address_1"] == record["address_1"]
    assert result.processed_record["ncoa_moved"] is False
    assert result.processed_record["ncoa_reference_version_id"] == 9
    assert result.reason_code is None


def test_ncoa_batch_preserves_record_count() -> None:
    results = process_ncoa_records([{"last_name": "Stone", "address_1": "123 N MAIN ST", "zip": "62701"}, {"last_name": "Unknown", "address_1": "999 UNKNOWN RD", "zip": "00000"}], _reference(), reference_version_id=9)
    assert len(results) == 2
    assert [result.matched for result in results] == [True, False]


def test_expanded_axis_demo_reference_moves_anderson_after_cass() -> None:
    reference_path = Path(__file__).resolve().parents[1] / "app" / "db" / "demo_data" / "ncoa_axis_expanded.csv"
    reference = pl.read_csv(reference_path, infer_schema_length=100)
    result = process_ncoa_record(
        {"last_name": "Anderson", "address_1": "8164 N BAKER ST", "city": "Christinefort", "state": "IN", "zip": "20459-1003"},
        reference,
        reference_version_id=1,
    )
    assert result.matched is True
    assert result.processed_record["address_1"] == "200 N RILEY AVE"
    assert result.processed_record["state"] == "WI"
    assert result.processed_record["zip"] == "88908-2000"
