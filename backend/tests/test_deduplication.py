from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Campaign, Partner, ProspectRecord, RecordLineage, RulesetVersion, Run, RunStepMetric
from app.db.session import Base
from app.services.deduplication import DeduplicationCandidate, choose_survivor, deduplicate_run


def test_choose_survivor_prefers_most_recent_then_completeness() -> None:
    candidates = [
        DeduplicationCandidate("old", "run-1", 1, "key", "2026-12-01", 7, 1),
        DeduplicationCandidate("new-incomplete", "run-2", 1, "key", "2026-12-09", 5, 1),
        DeduplicationCandidate("new-complete", "run-3", 1, "key", "2026-12-09", 7, 2),
    ]

    decision = choose_survivor(candidates)

    assert decision.survivor_id == "new-complete"
    assert decision.duplicate_ids == ("new-incomplete", "old")


def test_deduplicate_run_groups_same_campaign_and_is_idempotent() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        partner = Partner(code="TEST_BANK", name="Test Bank")
        db.add(partner)
        db.flush()
        campaign = Campaign(partner_id=partner.id, name="Test Campaign", product_code="TEST")
        db.add(campaign)
        db.flush()
        ruleset = RulesetVersion(
            version_number=9001,
            validation_rules_json={},
            hygiene_rules_json={},
            match_key_config_json={"fields": ["last_name", "address_1", "zip5"], "survivorship_rule": "most_recent_then_complete"},
            scoring_config_json={},
        )
        db.add(ruleset)
        db.flush()
        old_run = Run(
            id="run-old",
            partner_id=partner.id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            raw_file_name="old.csv",
            raw_file_uri="raw/old.csv",
            raw_checksum_sha256="a" * 64,
            received_date="2026-12-01",
        )
        new_run = Run(
            id="run-new",
            partner_id=partner.id,
            campaign_id=campaign.id,
            ruleset_version_id=ruleset.id,
            raw_file_name="new.csv",
            raw_file_uri="raw/new.csv",
            raw_checksum_sha256="b" * 64,
            received_date="2026-12-09",
        )
        db.add_all([old_run, new_run])
        db.flush()
        old_record = ProspectRecord(
            id="record-old", run_id=old_run.id, partner_id=partner.id, raw_row_num=1,
            status="PASSED", final_step="NCOA", match_key="same-key", last_name="Smith", address_1="123 Main St", zip_code="60601",
        )
        new_record = ProspectRecord(
            id="record-new", run_id=new_run.id, partner_id=partner.id, raw_row_num=1,
            status="PASSED", final_step="NCOA", match_key="same-key", first_name="Ava", last_name="Smith", address_1="123 Main St", city="Chicago", state="IL", zip_code="60601",
        )
        unique_record = ProspectRecord(
            id="record-unique", run_id=new_run.id, partner_id=partner.id, raw_row_num=2,
            status="PASSED", final_step="NCOA", match_key="unique-key", last_name="Jones", address_1="9 Oak Ave", zip_code="60602",
        )
        db.add_all([old_record, new_record, unique_record])
        db.commit()

        summary = deduplicate_run(
            db,
            run_id=new_run.id,
            match_key_config=ruleset.match_key_config_json,
        )
        db.commit()

        assert summary.in_count == 2
        assert summary.survivor_count == 1
        assert summary.duplicate_count == 1
        # Historical campaign records remain immutable. The new run is
        # rejected against the existing campaign survivor instead.
        assert old_record.status == "PASSED"
        assert old_record.survivor_record_id is None
        assert new_record.status == "DEDUP_DUPLICATE"
        assert new_record.survivor_record_id == old_record.id
        assert unique_record.status == "PASSED"
        assert db.query(RunStepMetric).filter_by(run_id=new_run.id, step_name="DEDUPLICATION").count() == 1
        assert db.query(RecordLineage).filter_by(record_id=new_record.id, step_name="DEDUPLICATION").count() == 1

        repeated = deduplicate_run(db, run_id=new_run.id, match_key_config=ruleset.match_key_config_json)

        assert repeated.in_count == summary.in_count
        assert repeated.duplicate_count == summary.duplicate_count
        assert db.query(RunStepMetric).filter_by(run_id=new_run.id, step_name="DEDUPLICATION").count() == 1
        assert db.query(RecordLineage).filter_by(record_id=new_record.id, step_name="DEDUPLICATION").count() == 1
    finally:
        db.close()
